"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/xml_review.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    XML descargados de una empresa con su estatus de validación:

        OK · OK (aceptada) · Revisar · Corregir · Cancelado · Sin validar

    Junta los XML con la metadata, el Excel de Bancos y las listas 69-B, y
    aplica las reglas de xml_rules.py. El estatus se calcula cada vez, porque
    cambia si se paga, se cancela o el proveedor entra a la lista del SAT.

    Se guardan solo dos cosas:
    - Lo leído de cada archivo (data/validacion.db), para no releer los que no
      cambiaron. Si se borra, se vuelve a formar.
    - Lo que el contador aceptó, con su nota (Documentos\\SATDownloaderPro\\
      Validación\\<RFC>\\aceptadas.json).
===============================================================================
"""

from __future__ import annotations

import os
import pickle
import sqlite3
import threading
import zlib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import requests
from openpyxl import Workbook

from reports import bank_book, diot, duplicates, efos_69b, xml_rules
from reports.diot import MONEY, ZERO
from reports.missing_xml import metadata_folder, saved_metadata
from reports.xml_rules import FIX, NOTE, REVIEW, Issue, Xml

OK, ACCEPTED, CANCELLED, UNCHECKED = "OK", "OK (aceptada)", "Cancelado", "Sin validar"
STATES = (FIX, REVIEW, NOTE, OK, ACCEPTED, CANCELLED, UNCHECKED)
ALERTS = (FIX, REVIEW)
RECEIVED, ISSUED = "Recibidos", "Emitidos"
UNSORTED = "Sin clasificar"
KINDS = {"I": "Ingreso", "E": "Egreso", "P": "Pago", "N": "Nómina", "T": "Traslado"}
VALID, NO_METADATA = "Vigente", "Sin metadata"
NO_POLICY = "Sin póliza"
MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
WEEKDAYS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
LIST_DAYS = 7
"""Cada cuántos días se vuelve a bajar la lista 69-B."""

READING = 1
"""Súbalo si cambia cómo se lee un dato: se vuelve a leer todo."""
CACHE_VERSION = zlib.crc32(repr([READING, *(
    [item.name for item in fields(kind)]
    for kind in (Xml, xml_rules.PaymentLine, diot.Cfdi, diot.Payment, diot.PaidRow, duplicates.Transfer))]).encode()) & 0x7FFFFFFF
"""Cambia sola si cambian los datos que se guardan."""
_TURN = threading.Lock()
READERS = 8
START_SECONDS = 60


def long_day(value: date | None) -> str:
    return f"{WEEKDAYS[value.weekday()]} {value:%d/%m/%Y}" if value else ""


@dataclass(slots=True)
class Row:
    xml: Xml
    month: str
    """Carpeta AAAA-MM."""
    state: str
    issues: list[Issue] = field(default_factory=list)
    """Lo que sigue pendiente."""
    accepted: list[Issue] = field(default_factory=list)
    note: str = ""
    compared: list[str] = field(default_factory=list)
    """Lo que dice el complemento y lo que registró contabilidad."""
    policy: str = ""
    """Pólizas de registro y de pago, «Sin póliza», o vacío si no la necesita o no se sabe."""
    sat: str = VALID
    is_new: bool = False

    @property
    def incidences(self) -> str:
        """Clasificación corta de lo que está mal, para la lista."""

        keys = [issue.key for issue in self.issues]
        if "late_complement" in keys:  # la fecha del mismo mes no pide nada: queda en el detalle
            keys = [key for key in keys if key != "pay_date"]
        return " · ".join(dict.fromkeys(xml_rules.INCIDENCE[key] for key in keys))

    @property
    def visor(self) -> set[tuple[int, int]]:
        """Año y mes de los visores que cambian con este complemento emitido después del límite."""

        if not self.xml.issued or not any(issue.key == "late_complement" for issue in self.issues):
            return set()
        return {(line.day.year, line.day.month) for line in self.xml.payments if self.xml.issued > xml_rules.complement_limit(line.day)}

    @property
    def alert(self) -> bool:
        """¿Hay algo que hacer? Las observaciones del mismo mes no piden nada."""

        return self.state in ALERTS or bool(self.visor)

    @property
    def wrong(self) -> str:
        """El motivo exacto, con sus datos."""

        return "; ".join(issue.text for issue in self.issues)

    @property
    def total(self) -> Decimal:
        """Total en pesos; en los complementos, lo pagado."""

        if self.xml.kind == "P" and self.xml.payments:
            return sum((payment.amount for payment in self.xml.payments), ZERO)
        return self.xml.total * self.xml.rate


@dataclass(slots=True)
class Review:
    rfc: str
    side: str
    year: int
    rows: list[Row]
    nearby: list[Row] = field(default_factory=list)
    """Los recibidos del año anterior y el siguiente: un pago del mes puede ser de una factura del otro año."""
    copies: int = 0
    """Archivos con un folio fiscal que ya estaba."""
    notes: list[str] = field(default_factory=list)
    """Qué fuentes se usaron y cuáles faltaron: «Bancos: …», «Lista 69-B: …»."""
    moved: str = ""
    """Lo que se apartó de Recibidos en esta lectura; vacío si nada."""

    @property
    def months(self) -> list[str]:
        return sorted({row.month for row in self.rows}, reverse=True)

    def of(self, uuids: Iterable[str]) -> list[Row]:
        wanted = set(uuids)
        return [row for row in (*self.rows, *self.nearby) if row.xml.uuid in wanted]


# ----------------------------------------------------------------------
# Lo ya leído
# ----------------------------------------------------------------------


class Cache:
    """Lo leído de cada archivo, por ruta, fecha y tamaño."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=60)
        try:
            self._prepare(connection)
        except sqlite3.DatabaseError as error:
            connection.close()
            if isinstance(error, sqlite3.OperationalError):
                raise  # en uso
            self.path.unlink(missing_ok=True)  # dañada: solo guarda lo ya leído, se vuelve a formar
            connection = sqlite3.connect(self.path, timeout=60)
            self._prepare(connection)
        return connection

    @staticmethod
    def _prepare(connection: sqlite3.Connection) -> None:
        if connection.execute("PRAGMA user_version").fetchone()[0] != CACHE_VERSION:
            connection.execute("DROP TABLE IF EXISTS archivo")
            connection.execute(f"PRAGMA user_version = {CACHE_VERSION}")
        connection.execute("CREATE TABLE IF NOT EXISTS archivo (grupo TEXT, ruta TEXT, sello TEXT, datos BLOB, PRIMARY KEY (grupo, ruta))")

    def read(self, group: str) -> dict[str, tuple[str, bytes]]:
        try:
            with closing(self._open()) as connection:
                return {path: (stamp, data) for path, stamp, data in
                        connection.execute("SELECT ruta, sello, datos FROM archivo WHERE grupo = ?", (group,))}
        except (sqlite3.DatabaseError, OSError):
            return {}  # en uso: se lee de los archivos

    def write(self, group: str, items: list[tuple[str, str, bytes]], gone: Iterable[str] = ()) -> None:
        try:
            with closing(self._open()) as connection, connection:
                connection.executemany("DELETE FROM archivo WHERE grupo = ? AND ruta = ?", [(group, path) for path in gone])
                connection.executemany("INSERT OR REPLACE INTO archivo VALUES (?, ?, ?, ?)", [(group, *item) for item in items])
        except (sqlite3.DatabaseError, OSError):
            pass  # solo ahorra tiempo: sin ella el resultado es el mismo

    def file(self, group: str, path: Path, reader: Callable[[Path], object]):
        """Lo que da «reader» de un archivo, sin repetirlo si no ha cambiado."""

        info = path.stat()
        stamp = f"{info.st_mtime_ns} {info.st_size}"
        saved = self.read(group).get(str(path))
        if saved and saved[0] == stamp:
            return pickle.loads(saved[1])
        value = reader(path)
        self.write(group, [(str(path), stamp, pickle.dumps(value, pickle.HIGHEST_PROTOCOL))])
        return value


def _files(folder: Path, years: set[int]) -> list[tuple[str, os.DirEntry]]:
    """Archivos XML por mes; los que no se pudieron clasificar van en el mes en que se bajaron."""

    found = []
    if not folder.is_dir():
        return found
    with os.scandir(folder) as places:
        for place in places:
            name = place.name
            monthly = len(name) == 7 and name[4] == "-" and name[:4].isdigit() and name[5:].isdigit()
            if not place.is_dir() or not (name == UNSORTED or (monthly and int(name[:4]) in years)):
                continue
            with os.scandir(place.path) as entries:
                for entry in entries:
                    if not entry.name.lower().endswith(".xml"):
                        continue
                    month = name if monthly else f"{datetime.fromtimestamp(entry.stat().st_mtime):%Y-%m}"
                    if int(month[:4]) in years:
                        found.append((month, entry))
    return sorted(found, key=lambda pair: (pair[0], pair[1].name))


def years_since(folder: Path, since: float) -> list[int]:
    """Años que tienen archivos creados desde esa hora."""

    years = {int(place.name[:4]) for place in Path(folder).glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]")} | {date.today().year}
    return sorted({int(month[:4]) for month, entry in _files(Path(folder), years) if entry.stat().st_ctime >= since})


def _pool(count: int) -> ThreadPoolExecutor:
    """Hilos para leer; ninguno empieza hasta que todos prepararon la hoja del sello."""

    workers = max(1, min(READERS, count))
    ready = threading.Barrier(workers)

    def start() -> None:
        try:
            xml_rules.prepare_seal()
        finally:
            ready.wait(START_SECONDS)

    return ThreadPoolExecutor(workers, initializer=start)


def read_folder(
    folder: Path, rfc: str, years: set[int], cache: Cache, issued: bool = False, progress: Callable[[str], None] = lambda _: None,
) -> list[tuple[str, Xml, float]]:
    """Mes, contenido y hora en que se creó cada archivo."""

    files = _files(folder, years)
    group = str(folder)
    saved = cache.read(group)
    stamps = {entry.path: f"{entry.stat().st_mtime_ns} {entry.stat().st_size}" for _, entry in files}
    contents = {path: pickle.loads(saved[path][1]) for path, stamp in stamps.items() if path in saved and saved[path][0] == stamp}
    pending = [path for path in stamps if path not in contents]
    if pending:
        fresh = []
        with _pool(len(pending)) as pool:
            for number, (path, xml) in enumerate(zip(pending, pool.map(lambda path: xml_rules.read(Path(path), rfc, issued), pending)), 1):
                contents[path] = xml
                fresh.append((path, stamps[path], pickle.dumps(xml, pickle.HIGHEST_PROTOCOL)))
                if number % 500 == 0:
                    progress(f"Leyendo XML: {number:,} de {len(pending):,}…")
        cache.write(group, fresh)
    # Los que ya no están, solo de los años que se revisaron.
    gone = [path for path in saved if path not in stamps and not Path(path).exists()] if len(saved) > len(stamps) else []
    if gone:
        cache.write(group, [], gone)
    return [(month, contents[entry.path], entry.stat().st_ctime) for month, entry in files]


# ----------------------------------------------------------------------
# Lo aceptado por el contador
# ----------------------------------------------------------------------


class Accepted:
    """
    Lo que el contador revisó y aceptó: una factura, o una regla para todas
    las de un proveedor. Una falla nueva en la misma factura vuelve a salir.
    """

    FILE = "aceptadas.json"

    def __init__(self, folder: Path) -> None:
        self.path = Path(folder) / self.FILE
        data = diot._read_json(self.path)
        self.invoices: dict[str, dict] = data.get("facturas", {})
        self.suppliers: dict[str, dict] = data.get("proveedores", {})

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        diot._write_json(self.path, {"facturas": self.invoices, "proveedores": self.suppliers})

    def accept(self, row: Row, note: str, supplier: bool = False, today: date | None = None) -> None:
        when = f"{today or date.today():%Y-%m-%d}"
        target = self.suppliers.setdefault(row.xml.issuer, {}) if supplier else self.invoices.setdefault(row.xml.uuid, {})
        for issue in row.issues:
            if supplier and issue.rule.level != REVIEW:
                continue  # un incumplimiento se acepta factura por factura
            target[issue.key] = {"nota": note, "fecha": when}
        self._save()

    def undo(self, row: Row) -> None:
        self.invoices.pop(row.xml.uuid, None)
        rules = self.suppliers.get(row.xml.issuer, {})
        for issue in row.accepted:
            rules.pop(issue.key, None)
        if not rules:
            self.suppliers.pop(row.xml.issuer, None)
        self._save()

    def split(self, row: Row) -> None:
        """Separa lo pendiente de lo aceptado y pone el estatus."""

        one, all_ = self.invoices.get(row.xml.uuid, {}), self.suppliers.get(row.xml.issuer, {})
        every = [*row.issues, *row.accepted]
        row.accepted = [issue for issue in every if issue.key in one or issue.key in all_]
        row.issues = [issue for issue in every if issue not in row.accepted]
        notes = [(one.get(issue.key) or all_[issue.key]).get("nota", "") for issue in row.accepted]
        row.note = "; ".join(dict.fromkeys(note for note in notes if note))
        if row.issues:
            row.state = min((issue.rule.level for issue in row.issues), key=xml_rules.LEVELS.index)
        elif row.state != CANCELLED:
            row.state = ACCEPTED if row.accepted else OK


# ----------------------------------------------------------------------
# Revisión
# ----------------------------------------------------------------------


def sat_lists(folder: Path, today: date) -> tuple[list[efos_69b.SatList], list[str]]:
    """Listas 69-B: la copia guardada, o la del SAT si ya tiene varios días."""

    copies = [Path(folder) / name for _, name in efos_69b.SOURCES.values()]
    recent = all(path.exists() and date.fromtimestamp(path.stat().st_mtime) > today - timedelta(days=LIST_DAYS) for path in copies)
    try:
        lists, notes = efos_69b.load_lists(Path(folder), download=not recent)
    except (ValueError, OSError, requests.RequestException) as error:
        return [], [f"Lista 69-B: no se revisó. {error}"]
    return lists, [*(f"Lista 69-B: {note}" for note in notes), *(f"Lista 69-B: del SAT al {item.updated}." for item in lists if item.article == "69-B" and item.updated)]


def _book(cache: Cache, files: list[Path], notes: list[str]) -> tuple[dict[str, diot.PaidRow], list[duplicates.Transfer] | None, dict]:
    control: dict[str, diot.PaidRow] = {}
    payments: dict[str, list] = {}
    bank: list[duplicates.Transfer] | None = None
    for path in dict.fromkeys(Path(item) for item in files):
        try:
            rows, moves = cache.file("bancos", path, lambda book: (diot.read_payment_control(book), duplicates.read_bank(book)))
            for folio, options in cache.file("pagos", path, bank_book.read_payments).items():
                payments.setdefault(folio, []).extend(options)
        except (OSError, ValueError, KeyError) as error:
            notes.append(f"Bancos: no se pudo leer {path.name}. {error}")
            continue
        control.update(rows or {})
        if moves:
            bank = [*(bank or []), *moves]
        notes.append(f"Bancos: {path.name}, guardado el {datetime.fromtimestamp(path.stat().st_mtime):%d/%m/%Y %H:%M}.")
    if not files:
        notes.append("Bancos: sin Excel, no se revisan las reglas que necesitan la fecha de pago.")
    return control, bank, payments


def _with_month(policy: str, day: date | None) -> str:
    """La numeración de las pólizas empieza otra vez cada mes: sin el mes no se encuentra."""

    return f"{policy} ({MONTHS[day.month - 1]})" if day else policy


def policies(xml: Xml, control: dict[str, diot.PaidRow], cancelled: bool) -> str:
    """
    Póliza de un recibido según el control de pagos. La del complemento es la
    del pago de sus facturas. Una cancelada no la necesita.
    """

    if not control or xml.kind not in ("I", "E", "P") or xml.problem:
        return ""
    if xml.kind == "P":
        rows = [control[document] for payment in xml.payments for document, _ in payment.documents if document in control]
        if not rows:
            return ""  # sus facturas son de otro año
        found = list(dict.fromkeys("pago " + _with_month(row.payment_policy, row.paid) for row in rows if row.payment_policy))
    else:
        row = control.get(xml.uuid)
        found = [_with_month(row.policy, row.booked)] if row and row.policy else []
        if row and row.payment_policy:
            found.append("pago " + _with_month(row.payment_policy, row.paid))
    return " · ".join(found) or ("" if cancelled else NO_POLICY)


def load(
    base: Path | str, rfc: str, side: str, year: int, cache: Cache, accepted: Accepted, bank_files: list[Path | str] = (),
    lists_folder: Path | None = None, today: date | None = None, since: float | None = None,
    progress: Callable[[str], None] = lambda _: None, tidy: Callable[[list], Any] | None = None,
) -> Review:
    """
    Los XML del año con su estatus. Para los recibidos se leen también el
    año anterior y el siguiente, donde pueden estar la factura o su
    complemento. «since» marca como nuevos los creados desde esa hora. «tidy»
    aparta lo que no va en Recibidos (core/stray_files.py).
    """

    base, rfc, today = Path(base), rfc.upper(), today or date.today()
    result = Review(rfc, side, year, [])
    received = side == RECEIVED
    with _TURN:  # dos lecturas a la vez harían el trabajo dos veces
        files = read_folder(base / side / rfc, rfc, {year - 1, year, year + 1} if received else {year}, cache, not received, progress)
        if received and tidy is not None:
            progress("Revisando que todo sea recibido…")
            tidied = tidy(files)
            files, result.moved = tidied.files, tidied.summary
            result.notes += tidied.notes
        progress("Validando…" if received else "Preparando la lista…")
        used, metadata = saved_metadata(metadata_folder(base, side, rfc))
        if not used:
            result.notes.append("Cancelados: sin metadata, no se sabe qué facturas están canceladas.")
        control, bank, payments = _book(cache, [Path(item) for item in bank_files], result.notes) if received else ({}, None, {})

    cancelled = {uuid: diot._date(str(row.get("FechaCancelacion") or "")) for uuid, row in metadata.items() if str(row.get("Estatus", "")).strip() == "0"}
    cancelled |= {xml.uuid: cancelled.get(xml.uuid) for _, xml, _ in files if xml.cancelled_notice}
    issues: dict[str, list[Issue]] = {}
    compared: dict[str, list[str]] = {}
    if received:
        lists = []
        if lists_folder is not None:
            lists, notes = sat_lists(lists_folder, today)
            result.notes += notes
        context = xml_rules.Context(rfc, today, cancelled, control, bank, lists, payments)
        issues = xml_rules.check([xml for _, xml, _ in files], context)
        compared = context.compared

    # Un folio repetido se muestra una vez; el XML legible va antes que el aviso.
    seen: set[str] = set()
    for month, xml, created in sorted(files, key=lambda item: bool(item[1].problem)):
        if xml.uuid and xml.uuid in seen:
            result.copies += int(month[:4]) == year
            continue
        seen.add(xml.uuid)
        row = Row(xml, month, OK if received else UNCHECKED, is_new=since is not None and created >= since)
        row.sat = CANCELLED if xml.uuid in cancelled else VALID if xml.uuid in metadata else NO_METADATA
        if row.sat == CANCELLED:
            row.state = CANCELLED
        row.issues = list(issues.get(xml.uuid, ()))
        row.compared = compared.get(xml.uuid, [])
        if received:
            row.policy = policies(xml, control, row.sat == CANCELLED)
        if xml.problem and row.sat != CANCELLED:
            row.issues = [Issue("unreadable", f"No es un CFDI: {xml.problem[0].lower()}{xml.problem[1:].rstrip('.')}")]
        elif received and not xml.uuid:  # sin folio fiscal no se puede comparar con nada más
            row.issues = [Issue("stamp", xml_rules.RULES["stamp"].name)]
        if received:
            accepted.split(row)
        elif xml.problem and row.sat != CANCELLED:
            row.state = FIX
        (result.rows if int(month[:4]) == year else result.nearby).append(row)
    result.rows.sort(key=lambda row: (row.xml.issued or date.min, row.xml.issuer_name, row.xml.folio), reverse=True)
    return result


# ----------------------------------------------------------------------
# Textos
# ----------------------------------------------------------------------


def summary(rows: list[Row]) -> str:
    """«118 OK, 4 por revisar y 2 por corregir»."""

    count = Counter(row.state for row in rows)
    noted = f" ({count[NOTE]:,} con observaciones)" if count[NOTE] else ""
    parts = [f"{count[OK] + count[ACCEPTED] + count[NOTE]:,} OK{noted}", f"{count[REVIEW]:,} por revisar", f"{count[FIX]:,} por corregir"]
    if count[CANCELLED]:
        parts.append(f"{count[CANCELLED]:,} " + ("cancelado" if count[CANCELLED] == 1 else "cancelados"))
    return ", ".join(parts[:-1]) + " y " + parts[-1]


def visor_notice(rows: list[Row]) -> str:
    """«Actualizar visor de octubre y noviembre de 2026: 9 complementos emitidos después.»"""

    late = [row for row in rows if row.visor]
    if not late:
        return ""
    years: dict[int, set[int]] = defaultdict(set)
    for year, month in set().union(*(row.visor for row in late)):
        years[year].add(month)
    names = [xml_rules._join([diot.MONTHS[month - 1] for month in sorted(months)], 12) + f" de {year}" for year, months in sorted(years.items())]
    many = "complemento emitido" if len(late) == 1 else "complementos emitidos"
    return f"Actualizar visor de {xml_rules._join(names)}: {len(late):,} {many} después."


def by_rule(rows: list[Row], level: str = "") -> list[tuple[str, int]]:
    """Cuántas facturas tiene cada falla, de más a menos."""

    found = Counter(key for row in rows for key in {issue.key for issue in row.issues} if not level or xml_rules.RULES[key].level == level)
    return [(xml_rules.RULES[key].name, count) for key, count in found.most_common()]


def of_worksheet(review: Review, sheet: diot.Worksheet) -> list[Row]:
    """Las facturas y complementos que entran en la DIOT del mes, o que faltan por decidir."""

    return review.of(uuid for entry in sheet.entries if entry.enters is not False for uuid in (entry.invoice, entry.cfdi.uuid))


def warning(rows: list[Row]) -> str:
    """Aviso para la DIOT y Validar IVA: lo que incumple un requisito."""

    wrong = [row for row in rows if row.state == FIX]
    if not wrong:
        return ""
    reasons = "; ".join(f"{name} ({count})" for name, count in by_rule(wrong, FIX))
    return f"{len(wrong)} factura(s) del mes están por corregir en «XML Descargados»: {reasons}."


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------

COLUMNS = ("Estatus", "Qué está mal", "Detalle", "Fecha", "Proveedor", "Total", "Póliza", "RFC", "Serie", "Folio", "Folio fiscal", "Tipo", "Método", "Forma de pago",
           "Estado SAT", "Fundamento", "Qué pedir", "Nota")
WIDTHS = (22, 34, 90, 12, 40, 16, 30, 16, 10, 16, 39, 10, 9, 10, 13, 44, 70, 50)


def write_excel(rows: list[Row], title: str, output: Path | str, notes: list[str] = ()) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    page = book.active
    page.title = "Resumen"
    diot._header(page, ["Qué está mal", "Motivo", "Estatus", "Facturas", "Total", "Fundamento"], {1: 32, 2: 52, 3: 14, 4: 11, 5: 18, 6: 50})
    totals: dict[str, list[Decimal]] = defaultdict(list)
    for row in rows:
        for key in {issue.key for issue in row.issues}:
            totals[key].append(row.total)
    for key, rule in xml_rules.RULES.items():
        if key in totals:
            page.append([xml_rules.INCIDENCE[key], rule.name, rule.level, len(totals[key]), sum(totals[key], ZERO), rule.law])
            page.cell(page.max_row, 5).number_format = MONEY
    page.auto_filter.ref = page.dimensions
    for text in ("", title, summary(rows).capitalize() + ".", "Una factura puede salir en varios renglones: no sume los totales.", *notes):
        page.append([text])

    _sheet(book, "Por corregir", [row for row in rows if row.state == FIX])
    _sheet(book, "Por revisar", [row for row in rows if row.state == REVIEW])
    _sheet(book, "Con observaciones", [row for row in rows if row.state == NOTE])
    page = book.create_sheet("Qué pedir")
    diot._header(page, ["Proveedor", "RFC", "Qué está mal", "Motivo", "Qué pedir", "Facturas", "Total", "Folios"], {1: 40, 2: 16, 3: 32, 4: 48, 5: 70, 6: 10, 7: 16, 8: 90})
    asked: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in rows:
        for key in {issue.key for issue in row.issues if issue.rule.level == FIX}:
            asked[(row.xml.issuer, key)].append(row)
    for (issuer, key), mine in sorted(asked.items(), key=lambda pair: (pair[1][0].xml.issuer_name, xml_rules.ORDER[pair[0][1]])):
        rule = xml_rules.RULES[key]
        folios = ", ".join((row.xml.series + row.xml.folio) or row.xml.uuid[:8] or row.xml.path.name for row in mine)
        page.append([mine[0].xml.issuer_name, issuer, xml_rules.INCIDENCE[key], rule.name, rule.ask, len(mine), sum((row.total for row in mine), ZERO), folios[:32000]])
        page.cell(page.max_row, 7).number_format = MONEY
    page.auto_filter.ref = page.dimensions
    _sheet(book, "Todos", rows)
    book.save(output)
    book.close()
    return output


def _sheet(book: Workbook, name: str, rows: list[Row]) -> None:
    page = book.create_sheet(name)
    diot._header(page, list(COLUMNS), dict(enumerate(WIDTHS, start=1)))
    for number, row in enumerate(rows, start=2):
        xml = row.xml
        page.append([row.state, row.incidences, row.wrong, xml.issued, xml.issuer_name, row.total, row.policy, xml.issuer, xml.series, xml.folio, xml.uuid, KINDS.get(xml.kind, xml.kind),
                     xml.method, xml.form, row.sat, "; ".join(dict.fromkeys(issue.rule.law for issue in row.issues)),
                     " ".join(dict.fromkeys(issue.rule.ask for issue in row.issues)), row.note])
        page.cell(number, 4).number_format, page.cell(number, 6).number_format = "dd/mm/yyyy", MONEY
    page.auto_filter.ref = page.dimensions

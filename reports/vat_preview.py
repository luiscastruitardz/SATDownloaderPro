"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/vat_preview.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    «Previo de IVA»: cuánto se pagaría si el mes cerrara en una fecha.

    Contabilidad va atrás del banco, así que a lo registrado en pólizas se
    suma lo que ya se movió en el banco y no tiene póliza: los cobros con su
    factura o complemento, las ventas de público en general y los pagos con
    su factura. Un pago que no coincide claramente no se suma: se muestra
    para confirmarlo.

    También compara contra el visor del SAT (hoja «Visor I»): qué trae uno
    que no trae el otro.

    Solo lee el Excel de Bancos (lo último guardado) y los XML.
===============================================================================
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook

from reports import diot, diot_visor, tax_sources, taxes, xml_review
from reports.diot import MONEY, ZERO
from reports.missing_xml import metadata_folder, saved_metadata
from reports.tax_sources import _day, _sheets, amount, plain
from reports.taxes import BOLD, _previous

PUBLIC = "XAXX010101000"
CASH = "01"
RATE = Decimal("0.16")
CENT = Decimal("0.01")
CLOSE = Decimal("1")
"""Diferencia aceptada entre un pago y su factura."""
EXACT = Decimal("0.05")
"""Lo mismo cuando se suman varios: con más holgura coincidirían por casualidad."""
PUBLIC_LIMIT = Decimal("20000")
"""Un depósito mayor sin factura no se toma como venta de público en general: se pide confirmarlo."""
BACK = 6
"""Meses anteriores de los que se buscan facturas pendientes."""
MANY = 26
"""Con más facturas del mismo proveedor solo se prueban sumas de facturas seguidas."""
PARTS_DAYS = 10
"""Días entre la factura y los pagos que juntos la cubren."""

SHEETS = {
    "bancos": ("fecha", "descripcion", "cargo", "abonos", "poliza"),
    "cfdi recibidos": ("fecha", "folio", "uuid", "rfc emisor", "nombre emisor", "metodo de pago", "total mxn", "iva 16%", "iva 8%",
                       "estatus sat", "poliza pago", "fecha pago", "pagado"),
    "cfdi emitidos": ("fecha", "folio", "uuid", "rfc receptor", "nombre receptor", "metodo de pago", "total mxn", "iva 16%", "iva 8%",
                      "retenido iva", "estatus sat", "poliza pago", "fecha pago", "pagado"),
    "tarjetas cto": ("fecha",),
    "visor i": (),
}
"""Hojas del Excel de Bancos y las columnas que se necesitan de cada una."""
OPTIONAL = ("tarjetas cto", "visor i")

INVOICED, CONFIRM, NO_INVOICE, CHECK, NO_VAT = (
    "Con factura", "Por confirmar", "Sin factura", "Cheque cobrado", "Sin IVA")

ONLY_PREVIEW, ONLY_VISOR = "Solo en el previo", "Solo en el visor"

NOT_SUPPLIER = (
    ("nomina", "Nómina"), ("prestamo", "Préstamo"), ("pago referenciado", "Impuestos"), ("sua", "Cuotas IMSS e Infonavit"),
    ("comision", "Comisión bancaria"),
)
OWN_DEPOSIT = ("prestamo", "transferencia de", "recepcion de cuenta", "devolucion")
OWN_LIMIT = Decimal("1000")
"""En depósitos chicos esas palabras las escribe el cliente de la cafetería."""
BANK_WORDS = frozenset("""spei del las los sas rfc iva mexicana por
    banamex banorte bbva mexico santander scotiabank hsbc inbursa banregio peibo spei traspaso cuenta pago
    pagos factura facturas fact servicios comercial comercializadora distribuidora grupo industrial industriales productos laguna torreon""".split())


@dataclass(slots=True)
class Invoice:
    uuid: str
    folio: str
    day: date
    rfc: str
    name: str
    method: str
    total: Decimal
    vat: Decimal
    pending: Decimal
    """Lo que falta de pagar o cobrar en la fecha de corte."""

    @property
    def pending_vat(self) -> Decimal:
        return self.vat if self.pending == self.total or not self.total else (self.vat * self.pending / self.total).quantize(CENT)


@dataclass(slots=True)
class Move:
    """Renglón del banco sin póliza."""

    row: int
    day: date
    text: str
    amount: Decimal
    kind: str = NO_INVOICE
    detail: str = ""
    name: str = ""
    vat: Decimal = ZERO
    invoices: list[Invoice] = field(default_factory=list)

    @property
    def possible(self) -> Decimal | None:
        """IVA de la factura posible, si está por confirmar; de un pago parcial, su parte."""

        if self.kind != CONFIRM or not self.invoices:
            return None
        vat, pending = (sum((getattr(invoice, name) for invoice in self.invoices), ZERO) for name in ("pending_vat", "pending"))
        return (vat * min(self.amount / pending, Decimal(1))).quantize(CENT)

    @property
    def folios(self) -> str:
        return ", ".join(invoice.folio or invoice.uuid[:8] for invoice in self.invoices)


@dataclass(slots=True)
class Entry:
    """Un importe de IVA que sí se suma, con su día."""

    day: date
    reference: str
    name: str
    amount: Decimal | None
    vat: Decimal
    detail: str = ""


@dataclass(slots=True)
class Books:
    """Lo que trae el Excel de Bancos."""

    path: Path
    ledger: list[tax_sources.Movement]
    bank: list[list]
    received: list[dict]
    issued: list[dict]
    limits: dict[str, date | None]
    visor: list[list] = field(default_factory=list)


@dataclass(slots=True)
class VisorSide:
    """IVA cobrado o acreditable: lo que dice el visor del mes contra el previo."""

    concept: str
    visor: Decimal
    xml: Decimal
    """Los XML descargados sumados como lo hace el visor: PUE por su fecha y complementos por fecha de pago."""
    preview: Decimal
    differences: list[taxes.Mismatch] = field(default_factory=list)


@dataclass(slots=True)
class Preview:
    rfc: str
    until: date
    charged: list[Entry] = field(default_factory=list)
    """IVA cobrado con póliza."""
    credited: list[Entry] = field(default_factory=list)
    """IVA acreditable con póliza."""
    collected: list[Entry] = field(default_factory=list)
    """Cobros sin póliza, con su factura o complemento."""
    public: list[Move] = field(default_factory=list)
    """Depósitos de público en general sin póliza ni factura global."""
    fees: list[Move] = field(default_factory=list)
    payments: list[Move] = field(default_factory=list)
    """Pagos del banco sin póliza, menos las comisiones."""
    deposits: list[Move] = field(default_factory=list)
    """Depósitos sin póliza que no se suman."""
    withheld: Decimal = ZERO
    """IVA que retuvieron los clientes en lo cobrado."""
    receivable: list[Invoice] = field(default_factory=list)
    payable: list[Invoice] = field(default_factory=list)
    limits: dict[str, date | None] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    visor: list[VisorSide] = field(default_factory=list)

    @property
    def paid(self) -> list[Move]:
        return [move for move in self.payments if move.kind == INVOICED]

    @property
    def unsettled(self) -> list[Move]:
        order = (CONFIRM, NO_INVOICE, CHECK, NO_VAT)
        return sorted((move for move in self.payments if move.kind != INVOICED), key=lambda move: (order.index(move.kind), move.day, move.row))

    @property
    def public_vat(self) -> Decimal:
        return included_vat(sum((move.amount for move in self.public), ZERO))

    @property
    def total_charged(self) -> Decimal:
        return _vat(self.charged) + _vat(self.collected) + self.public_vat

    @property
    def total_credited(self) -> Decimal:
        return _vat(self.credited) + _vat(self.paid) + _vat(self.fees)

    @property
    def net(self) -> Decimal:
        """A pagar; en negativo, a favor."""

        return self.total_charged - self.total_credited - self.withheld

    @property
    def booked(self) -> Decimal:
        return _vat(self.charged) - _vat(self.credited) - self.withheld

    def projected(self, marked: Iterable[str]) -> Decimal:
        """Cómo quedaría si se cobra y se paga lo marcado."""

        wanted = set(marked)
        return (self.net + sum((one.pending_vat for one in self.receivable if one.uuid in wanted), ZERO)
                - sum((one.pending_vat for one in self.payable if one.uuid in wanted), ZERO))

    def lines(self) -> list[tuple[str, Decimal, str, bool]]:
        """Concepto, importe, de dónde sale y si es un total."""

        public = sum((move.amount for move in self.public), ZERO)
        found = [
            ("IVA cobrado con póliza", _vat(self.charged), "Hoja IVA Tras", False),
            ("Cobros sin póliza, con factura o complemento", _vat(self.collected), "XML y banco", False),
            ("Ventas de público en general sin póliza (estimado)", self.public_vat, f"Depósitos por {public:,.2f}, con el 16% incluido", False),
            ("IVA cobrado", self.total_charged, "", True),
            ("IVA acreditable con póliza", _vat(self.credited), "Hoja IVA Acre", False),
            ("Pagos del banco sin póliza, con factura", _vat(self.paid), "Pagos cruzados con su factura", False),
            ("Comisiones bancarias sin póliza", _vat(self.fees), "Cobradas por el banco", False),
            ("IVA acreditable", self.total_credited, "", True),
        ]
        if self.withheld:
            found.append(("IVA retenido por clientes", self.withheld, "Hoja CFDI Emitidos", False))
        label = "IVA a favor" if self.net < 0 else "IVA por pagar"
        return [*found, (f"{label} al {self.until:%d/%m/%Y}", abs(self.net), "Antes de saldos a favor", True),
                ("Solo con lo registrado en pólizas", self.booked, "Para comparar", False)]

    def days(self) -> list[tuple[date, Decimal, Decimal, Decimal]]:
        """Día, cobrado, acreditable y lo acumulado por pagar."""

        charged, credited = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
        for one in (*self.charged, *self.collected):
            charged[one.day] += one.vat
        running = ZERO  # el IVA del público se redondea sobre el total, para que cuadre con el resumen
        for move in sorted(self.public, key=lambda item: item.day):
            charged[move.day] += included_vat(running + move.amount) - included_vat(running)
            running += move.amount
        for one in (*self.credited, *self.paid, *self.fees):
            credited[one.day] += one.vat
        found, total = [], ZERO
        for day in sorted({*charged, *credited}):
            total += charged[day] - credited[day]
            found.append((day, charged[day], credited[day], total))
        return found


def _vat(items) -> Decimal:
    return sum((item.vat for item in items), ZERO)


def included_vat(total: Decimal) -> Decimal:
    return (total / (1 + RATE) * RATE).quantize(CENT)


# ----------------------------------------------------------------------
# Excel de Bancos
# ----------------------------------------------------------------------


def _text(value) -> str:
    return str(int(value) if isinstance(value, float) and value.is_integer() else value if value is not None else "").strip()


def read_books(path: Path | str, company: str = "") -> Books:
    """Lee las hojas por el título de sus columnas. Avisa si falta alguna."""

    path = Path(path)
    visor: list[list] = []
    tables: dict[str, tuple[int, list[str], list[list]]] = {}
    for name, rows in _sheets(path, tuple(SHEETS)):
        needed = SHEETS.get(plain(name))
        if needed is None:
            continue
        if not needed:
            visor = rows
            continue
        header = next((index for index, row in enumerate(rows[:15]) if set(needed) <= {plain(cell) for cell in row}), None)
        if header is not None:
            tax_sources._check_owner(path, rows, company)
            tables[plain(name)] = header, [plain(cell) for cell in rows[header]], rows[header + 1:]
    missing = [name for name in SHEETS if name not in tables and name not in OPTIONAL]
    if missing:
        names = " y ".join(f"«{name.upper() if name.startswith('cfdi') else name.capitalize()}»" for name in missing)
        raise ValueError(f"{path.name} no trae la hoja {names} con las columnas que se necesitan.")

    def records(name: str) -> list[dict]:
        _, labels, rows = tables[name]
        column = {label: labels.index(label) for label in SHEETS[name]}
        return [{label: row[index] for label, index in column.items()} for row in rows if len(_text(row[column["uuid"]])) == 36]

    first, labels, rows = tables["bancos"]
    columns = [labels.index(label) for label in SHEETS["bancos"]]
    bank = [[first + 2 + index, *(row[column] for column in columns)] for index, row in enumerate(rows) if _day(row[columns[0]])]
    ledger = tax_sources.read_movements(path, company)
    limits: dict[str, date | None] = {}

    def last(days) -> date | None:
        return max((day for day in days if day and day <= date.today()), default=None)

    for label, kind in (("pólizas de ingresos", tax_sources.VAT_CHARGED), ("pólizas de egresos", tax_sources.VAT_CREDIT)):
        limits[label] = last(item.day for item in ledger if tax_sources.account_kind(item.account, item.name) == kind
                             and not tax_sources.closing(kind, item))
    limits["banco"] = last(_day(row[1]) for row in bank)
    if "tarjetas cto" in tables:
        _, labels, rows = tables["tarjetas cto"]
        limits["tarjetas"] = last(_day(row[labels.index("fecha")]) for row in rows)
    received, issued = records("cfdi recibidos"), records("cfdi emitidos")
    limits["facturas recibidas"] = last(_day(row["fecha"]) for row in received)
    limits["facturas emitidas"] = last(_day(row["fecha"]) for row in issued)
    return Books(path, ledger, bank, received, issued, limits, visor)


# ----------------------------------------------------------------------
# Facturas pendientes
# ----------------------------------------------------------------------


def _open_invoices(rows: list[dict], side: str, xmls: list, cancelled: set[str], since: date, until: date) -> list[Invoice]:
    """
    Facturas sin pagar en la fecha de corte: las del Excel y las que ya se
    descargaron pero no se han agregado al Excel. Las emitidas después del
    corte cuentan si ya se pagaron: hay proveedores que facturan días después.
    """

    found: dict[str, Invoice] = {}
    known: set[str] = set()
    for row in rows:
        uuid, day = _text(row["uuid"]).upper(), _day(row["fecha"])
        known.add(uuid)
        total = amount(row["total mxn"]) or ZERO
        if day is None or day < since or total <= 0 or uuid in cancelled or plain(row["estatus sat"]) != "vigente":
            continue
        paid_day = _day(row["fecha pago"])
        settled = amount(row["pagado"]) or ZERO if diot._policy(row["poliza pago"]) and not (paid_day and paid_day > until) else ZERO
        if total - settled <= CLOSE:
            continue
        found[uuid] = Invoice(uuid, _text(row["folio"]), day, _text(row[f"rfc {side}"]).upper(), _text(row[f"nombre {side}"]),
                              _text(row["metodo de pago"]).upper()[:3], total,
                              (amount(row["iva 16%"]) or ZERO) + (amount(row["iva 8%"]) or ZERO), total - settled)
    for xml in xmls:
        if xml.kind != "I" or not xml.uuid or xml.uuid in known or xml.uuid in cancelled or xml.issued is None or xml.issued < since:
            continue
        rfc, name = (xml.issuer, xml.issuer_name) if side == "emisor" else (xml.receiver, xml.receiver_name)
        total = (xml.total * xml.rate).quantize(CENT)
        if total > CLOSE:
            vat = (sum((line[3] for line in xml.vat), ZERO) * xml.rate).quantize(CENT)
            found[xml.uuid] = Invoice(xml.uuid, xml.series + xml.folio, xml.issued, rfc, name, xml.method, total, vat, total)
    return sorted(found.values(), key=lambda one: (one.day, one.folio))


# ----------------------------------------------------------------------
# Cruce de pagos con facturas
# ----------------------------------------------------------------------


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z]{3,}", plain(text)) if word not in BANK_WORDS}


def _account(text: str) -> str:
    """La cuenta o CLABE del beneficiario que escribe el banco."""

    found = re.search(r"(?<!\d)\d{10}(?:\d{2}|\d{6}|\d{8})?(?!\d)", text)
    return found[0] if found else ""


def known_accounts(books: Books, before: date) -> dict[str, set[str]]:
    """De quién es cada cuenta, según las facturas que ya pagó contabilidad con ella."""

    paid: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in books.received:
        if (day := _day(row["fecha pago"])) and (policy := diot._policy(row["poliza pago"])):
            paid[f"{day:%Y-%m}", policy].add(_text(row["rfc emisor"]).upper())
    owners: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for _, when, text, charge, _, policy in books.bank:
        day, account = _day(when), _account(_text(text))
        rfcs = paid.get((f"{day:%Y-%m}", diot._policy(policy)), ()) if day < before and account and amount(charge) else ()
        if len(rfcs) == 1:
            owners[account][next(iter(rfcs))] += 1
    # Una cuenta suelta puede venir de una póliza mal cruzada: cuentan los que se repiten.
    return {account: {rfc for rfc, times in found.items() if times * 4 >= max(found.values())} for account, found in owners.items()}


class _Suppliers:
    """Reconoce al proveedor en el texto del banco: por RFC, por su cuenta o por las palabras de su nombre."""

    def __init__(self, invoices: list[Invoice], accounts: dict[str, set[str]]) -> None:
        self.accounts = accounts
        self.words: dict[str, set[str]] = {}
        for invoice in invoices:
            self.words.setdefault(invoice.rfc, set()).update(_words(invoice.name))
        self.owners: dict[str, int] = defaultdict(int)
        for words in self.words.values():
            for word in words:
                self.owners[word] += 1

    def find(self, text: str) -> set[str]:
        rfc = re.search(r"RFC: ?([A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3})", text.upper())
        if rfc and rfc[1] in self.words:
            return {rfc[1]}
        words = _words(text)
        scores = {rfc: len(shared) for rfc, own in self.words.items()
                  if (shared := own & words) and (len(shared) > 1 or any(self.owners[word] == 1 for word in shared))}
        named = {rfc for rfc, score in scores.items() if score == max(scores.values())}
        owners = self.accounts.get(_account(text), set())
        return owners if 0 < len(owners) <= 3 and not owners & named else (owners & named or named)


def _has_folio(text: str, folio: str) -> bool:
    """El folio de 3 o más dígitos escrito en el concepto del pago; no cuentan fechas ni claves de rastreo."""

    digits = re.sub(r"\D", "", folio[-10:]).lstrip("0")
    concept = re.split(r"PAGO|FACT", text.upper(), maxsplit=1)
    return len(digits) >= 3 and len(concept) > 1 and bool(re.search(rf"(?<!\d)0*{digits}(?!\d)", concept[1]))


def _choose(options: list[tuple], text: str) -> tuple[tuple | None, bool]:
    """La opción clara, o la primera y False si hay varias con distinto IVA."""

    if not options:
        return None, False
    named = [option for option in options if all(_has_folio(text, invoice.folio) for invoice in option)]
    options = named or options
    return options[0], len({sum((invoice.pending_vat for invoice in option), ZERO) for option in options}) == 1


def _runs(invoices: list[Invoice], total: Decimal) -> list[tuple]:
    """Facturas seguidas del mismo proveedor que suman el pago: así se paga a quien factura diario."""

    found = []
    for rfc in {one.rfc for one in invoices}:
        own = [one for one in invoices if one.rfc == rfc]
        for first in range(len(own)):
            running = ZERO
            for last in range(first, len(own)):
                running += own[last].pending
                if running > total + EXACT:
                    break
                if last > first and abs(running - total) <= EXACT:
                    found.append(tuple(own[first:last + 1]))
    return found


def match(moves: list[Move], invoices: list[Invoice], accounts: dict[str, set[str]] | None = None) -> None:
    """Pone a cada pago su factura. Si no es clara lo deja por confirmar, con la factura posible."""

    suppliers = _Suppliers(invoices, accounts or {})
    used: set[str] = set()
    owners = {move.row: suppliers.find(move.text) for move in moves}

    def available(move: Move) -> list[Invoice]:
        return [invoice for invoice in invoices if invoice.uuid not in used and invoice.rfc in owners[move.row]]

    def assign(move: Move, chosen: tuple, clear: bool, detail: str) -> None:
        move.kind, move.detail, move.invoices, move.name = (INVOICED if clear else CONFIRM), detail, list(chosen), chosen[0].name
        if clear:
            move.vat = sum((invoice.pending_vat for invoice in chosen), ZERO)
            used.update(invoice.uuid for invoice in chosen)

    waiting = []
    # Primero los que dicen su folio: que otro pago del mismo importe no les gane la factura.
    for move in sorted(moves, key=lambda one: not any(_has_folio(one.text, invoice.folio) for invoice in available(one))):
        chosen, clear = _choose([(one,) for one in available(move) if abs(one.pending - move.amount) <= CLOSE], move.text)
        if chosen and clear:
            assign(move, chosen, True, "Mismo proveedor e importe")
        else:
            waiting.append((move, chosen))

    pending = []
    for move, similar in waiting:
        if similar and (options := [one for one in available(move) if abs(one.pending - move.amount) <= CLOSE]):
            assign(move, (options[0],), False, f"Hay {len(options)} facturas del mismo importe con distinto IVA")
            continue
        candidates, options = available(move), _runs(available(move), move.amount)
        if not options and len(candidates) <= MANY:
            for size in (2, 3, 4):
                options = [group for group in combinations(candidates, size) if len({one.rfc for one in group}) == 1
                           and abs(sum(one.pending for one in group) - move.amount) <= EXACT]
                if options:
                    break
        chosen, clear = _choose(options, move.text)
        if chosen:
            assign(move, chosen, clear, f"Suma de {len(chosen)} facturas" if clear else "Varias combinaciones de facturas dan ese importe")
        else:
            pending.append(move)

    # Varios pagos que juntos cubren una factura.
    for invoice in invoices:
        parts = [move for move in pending if owners[move.row] == {invoice.rfc} and move.kind == NO_INVOICE and move.amount < invoice.pending
                 and abs((move.day - invoice.day).days) <= PARTS_DAYS]
        if invoice.uuid in used or not 2 <= len(parts) <= 14:
            continue
        options = []
        for size in range(2, min(len(parts), 6) + 1):
            groups = [group for group in combinations(parts, size) if abs(sum(one.amount for one in group) - invoice.pending) <= EXACT]
            # Dos pagos del mismo importe dan lo mismo: se toma el primero.
            options = list({tuple(sorted(one.amount for one in group)): group for group in reversed(groups)}.values())
            if options:
                break
        if len(options) != 1:
            continue
        used.add(invoice.uuid)
        left = invoice.pending_vat
        for number, move in enumerate(options[0], start=1):
            assign(move, (invoice,), True, f"{len(options[0])} pagos cubren la factura")
            move.vat = left if number == len(options[0]) else (invoice.pending_vat * move.amount / invoice.pending).quantize(CENT)
            left -= move.vat

    for move in pending:
        if move.kind != NO_INVOICE:
            continue
        same = [one for one in invoices if one.uuid not in used and abs(one.pending - move.amount) <= EXACT]
        named = [one for one in available(move) if _has_folio(move.text, one.folio)]
        if named:
            assign(move, (named[0],), False, f"Menciona la factura, pero el importe es distinto ({named[0].pending:,.2f})")
        elif len(same) == 1 and move.amount % 100:
            assign(move, (same[0],), False, "Mismo importe, pero no se reconoce al proveedor en el banco")
        else:
            move.detail = "No hay factura descargada de ese proveedor con ese importe"


# ----------------------------------------------------------------------
# Previo
# ----------------------------------------------------------------------


def _unposted(books: Books, start: date, until: date) -> list[tuple[Move, bool]]:
    """
    Renglones del banco sin póliza a la fecha de corte, y si son depósitos.
    Uno con póliza de fecha posterior cuenta como sin póliza: así también
    sale bien el previo de un mes ya registrado.
    """

    later = {(f"{item.day:%Y-%m}", diot._policy(item.policy)) for item in books.ledger if item.day > until}
    found = []
    for number, when, text, charge, deposit, policy in books.bank:
        day = _day(when)
        name = diot._policy(policy)
        if not start <= day <= until or (name and (f"{day:%Y-%m}", name) not in later):
            continue
        for value, is_deposit in ((amount(charge), False), (amount(deposit), True)):
            if value and value > 0:
                found.append((Move(number, day, " ".join(_text(text).split()), value), is_deposit))
    return found


def build(rfc: str, until: date, books: Books, received: list, issued: list, cancelled: dict[str, set[str]]) -> Preview:
    """El previo con lo ya leído. received e issued son los XML; cancelled, los folios cancelados de cada lado."""

    start = until.replace(day=1)
    since = date.fromisoformat(f"{_previous(f'{until:%Y-%m}', BACK)}-01")
    result = Preview(rfc, until, limits=books.limits)
    for item in books.ledger:
        kind = tax_sources.account_kind(item.account, item.name)
        if kind in (tax_sources.VAT_CHARGED, tax_sources.VAT_CREDIT) and start <= item.day <= until and (vat := tax_sources.effect(kind, item)):
            (result.charged if kind == tax_sources.VAT_CHARGED else result.credited).append(
                Entry(item.day, item.policy, item.text, None, vat, item.reference))
    for row in books.issued:
        day = _day(row["fecha pago"])
        if day and start <= day <= until and diot._policy(row["poliza pago"]):
            result.withheld += amount(row["retenido iva"]) or ZERO

    moves = _unposted(books, start, until)
    _add_payments(result, [move for move, deposit in moves if not deposit],
                  _open_invoices(books.received, "emisor", received, cancelled["Recibidos"], since, until),
                  known_accounts(books, until), _without_vat(books, start, until))
    _add_collections(result, [move for move, deposit in moves if deposit],
                     _open_invoices(books.issued, "receptor", issued, cancelled["Emitidos"], since, until), issued, cancelled["Emitidos"], start)
    _add_visor(result, books, received, issued, cancelled)
    late = [f"{name} al {day:%d/%m}" for name, day in books.limits.items() if day and day < until]
    if late:
        result.warnings.append(f"Hay datos que no llegan al {until:%d/%m/%Y}: {', '.join(late)}. Lo posterior puede faltar.")
    return result


def _without_vat(books: Books, start: date, until: date) -> list[tuple[Move, str]]:
    """Pagos del banco con póliza de egreso que no tiene nada en el auxiliar de IVA acreditable."""

    posted = {(f"{item.day:%Y-%m}", diot._policy(item.policy)) for item in books.ledger
              if tax_sources.account_kind(item.account, item.name) == tax_sources.VAT_CREDIT}
    return [(Move(number, day, " ".join(_text(text).split()), value), name) for number, when, text, charge, _, policy in books.bank
            if start <= (day := _day(when)) <= until and (name := diot._policy(policy)).startswith("E")
            and (f"{day:%Y-%m}", name) not in posted and (value := amount(charge)) and value > 0]


def _add_payments(result: Preview, moves: list[Move], invoices: list[Invoice], accounts: dict[str, set[str]] | None = None,
                  posted: Iterable[tuple[Move, str]] = ()) -> None:
    suppliers = []
    for move in moves:
        text = plain(move.text)
        if text.startswith("iva"):
            move.kind, move.vat = NO_VAT, move.amount
            result.fees.append(move)
            continue
        reason = next((name for word, name in NOT_SUPPLIER if re.search(rf"\b{word}", text[:400])), "")
        if text.startswith("comision"):
            continue
        result.payments.append(move)
        if "cheque" in text[:20]:
            move.kind, move.detail = CHECK, "Se registra al expedirlo: confirme que tenga su póliza"
        elif reason:
            move.kind, move.detail = NO_VAT, reason
        else:
            suppliers.append(move)
    match(suppliers, invoices, accounts)
    used = {invoice.uuid for move in result.paid for invoice in move.invoices}
    # Una factura abierta que ya se pagó con una póliza sin IVA: casi siempre se registró con otro folio.
    posted = list(posted)
    match([move for move, _ in posted], [one for one in invoices if one.uuid not in used and one.vat], accounts)
    for move, policy in posted:
        if move.kind == INVOICED:
            move.kind, move.vat = CONFIRM, ZERO
            move.detail = f"Ya tiene póliza {policy}, pero su factura sigue sin pago y sin IVA registrado: revise el folio en la póliza"
            result.payments.append(move)
    result.payable = [one for one in reversed(invoices) if one.uuid not in used and one.vat and one.day <= result.until]


def _add_collections(result: Preview, moves: list[Move], invoices: list[Invoice], xmls: list, cancelled: set[str], start: date) -> None:
    """Complementos y facturas PUE sin póliza, depósitos que son de una factura y ventas de público en general."""

    open_ = {invoice.uuid: invoice for invoice in invoices}
    settled: set[str] = set()
    received: set[Decimal] = set()  # importes de los pagos que ya tienen complemento

    def add(day: date, invoice: Invoice, paid: Decimal, vat: Decimal, detail: str) -> None:
        result.collected.append(Entry(day, invoice.folio, invoice.name, paid, vat, detail))
        settled.add(invoice.uuid)

    for xml in xmls:
        if xml.kind != "P" or xml.uuid in cancelled:
            continue
        for line in xml.payments:
            for document, paid in line.documents if start <= line.day <= result.until else ():
                if invoice := open_.get(document):
                    share = min(paid / invoice.total, Decimal(1))
                    add(line.day, invoice, paid, (invoice.vat * share).quantize(CENT), f"Complemento {xml.series}{xml.folio}".strip())
                    received.add(line.amount)
    covered = date.min
    for invoice in invoices:
        if invoice.method == "PUE" and start <= invoice.day <= result.until and invoice.uuid not in settled:
            add(invoice.day, invoice, invoice.pending, invoice.pending_vat, "Factura PUE")
            if invoice.rfc == PUBLIC:
                covered = max(covered, invoice.day)  # la factura global ya trae esos depósitos

    for move in moves:
        text = plain(move.text)
        same = [one for one in invoices if one.rfc != PUBLIC and abs(one.pending - move.amount) <= EXACT]
        fresh = [one for one in same if one.uuid not in settled]
        if move.amount >= OWN_LIMIT and any(word in text for word in OWN_DEPOSIT):
            move.kind, move.detail = NO_VAT, "Préstamo, traspaso o devolución"
        elif move.amount in received or (same and not fresh):
            continue  # ya se sumó con su complemento o su factura
        elif fresh:
            chosen, clear = _choose([(one,) for one in fresh], move.text)
            move.invoices, move.name = list(chosen), chosen[0].name
            if clear:
                add(move.day, chosen[0], move.amount, chosen[0].pending_vat, "Depósito por el importe de la factura")
                continue
            move.kind, move.detail = CONFIRM, f"Hay {len(fresh)} facturas del mismo importe con distinto IVA"
        elif move.amount > PUBLIC_LIMIT:
            move.kind, move.detail = CONFIRM, "Sin factura por ese importe: puede ser un cobro, un préstamo o una devolución"
        elif re.fullmatch(r"spei [0-9a-f-]+", text):
            move.kind, move.detail = CONFIRM, "El banco no dice quién depositó y no hay factura por ese importe"
        else:
            if move.day > covered:
                result.public.append(move)
            continue
        result.deposits.append(move)
    result.deposits.sort(key=lambda move: (move.kind != CONFIRM, move.day, move.row))
    result.collected.sort(key=lambda one: (one.day, one.reference))
    result.receivable = [one for one in reversed(invoices)
                         if one.uuid not in settled and one.pending_vat and one.method != "PUE" and one.day <= result.until]


# ----------------------------------------------------------------------
# Visor del SAT
# ----------------------------------------------------------------------


def read_visor(rows: list[list], month: int) -> dict[tuple[str, str], Decimal]:
    """IVA del mes en cada tabla de la hoja: («emitidos» o «recibidos», «pue» o «pago») -> importe."""

    found: dict[tuple[str, str], Decimal] = {}
    side = kind = ""
    columns: dict[str, int] = {}
    for row in rows:
        first = plain(row[0]).rstrip(" :") if row else ""
        if first.startswith("natural"):
            side, kind, columns = diot_visor._beside(row), "", {}
        elif first == "tipo":
            kind, columns = diot_visor._beside(row), {}
        elif first == "periodo":
            columns = diot_visor._columns(row)
        elif first == diot.MONTHS[month - 1] and side and kind in ("pue", "pago") and "i16" in columns:
            found[side, kind] = sum((amount(row[columns[name]]) or ZERO for name in ("i16", "i8") if name in columns), ZERO)
    return found


def _add_visor(result: Preview, books: Books, received: list, issued: list, cancelled: dict[str, set[str]]) -> None:
    if str(result.until.year) not in books.path.stem:
        return  # la hoja no dice de qué año es
    seen = read_visor(books.visor, result.until.month)
    paid = [Entry(move.day, "", move.name or move.text, None, move.vat, move.folios) for move in result.paid]
    if result.fees:
        paid.append(Entry(result.fees[-1].day, "", f"Comisiones bancarias ({len(result.fees)})", None, _vat(result.fees)))
    for concept, side, name, xmls, entries, total in (
        ("IVA cobrado", "emitidos", "Emitidos", issued, [*result.charged, *result.collected], result.total_charged),
        ("IVA acreditable", "recibidos", "Recibidos", received, [*result.credited, *paid], result.total_credited),
    ):
        if (side, "pue") not in seen or (side, "pago") not in seen:
            continue
        items = _visor_items([xml for xml in xmls if xml.uuid not in cancelled[name]], books.issued if side == "emitidos" else books.received,
                             f"{result.until:%Y-%m}", side == "emitidos")
        one = VisorSide(concept, seen[side, "pue"] + seen[side, "pago"], sum((item.amount for item in items), ZERO), total)
        postings = []
        for entry in entries:
            text = f"{entry.name} {entry.detail if entry.amount is None else entry.reference}"
            move = tax_sources.Movement("", "", entry.day, entry.reference or entry.detail, text, entry.vat, ZERO,
                                        entry.detail if entry.amount is None else entry.reference)
            postings.append(taxes.Posting(move, entry.vat, taxes._tokens(text), set(taxes._words(text))))
        listed = {item.uuid for item in items}
        rows, party = (books.issued, "receptor") if side == "emitidos" else (books.received, "emisor")
        invoices = [SimpleNamespace(kind="I", uuid=uuid, folio=_text(row["folio"]), issuer_name=_text(row[f"nombre {party}"]),
                                    issued=_day(row["fecha"]), method=_text(row["metodo de pago"]).upper()[:3])
                    for row in rows if (uuid := _text(row["uuid"]).upper()) not in listed]
        one.differences = taxes._mismatches(items, postings, "Visor", ONLY_VISOR, lambda item: item.source[0],
                                            lambda invoice, _: _why_not_in_visor(invoice, f"{result.until:%Y-%m}"),
                                            lambda item: item.source[1], taxes._invoice_finder(invoices))
        for difference in one.differences:
            difference.side = {taxes.ONLY_BOOKS: ONLY_PREVIEW}.get(difference.side, difference.side)
            difference.detail = difference.detail.replace("Contabilidad ", "Previo ", 1)
        if side == "emitidos" and result.public_vat:
            one.differences.append(taxes.Mismatch(ONLY_PREVIEW, result.until, "", "Ventas de público en general", result.public_vat,
                                                  "Estimado: la factura global se emite al cierre del mes"))
        if gap := one.xml - one.visor:
            one.differences.append(taxes.Mismatch("Visor contra XML", None, "", "CFDI distintos entre el visor y los XML descargados", gap,
                                                  "Redondeo del visor" if abs(gap) <= diot_visor.TOLERANCE
                                                  else "El visor y los XML no son del mismo día: actualice el que esté atrasado"))
        result.visor.append(one)


def _why_not_in_visor(invoice, month: str) -> str:
    if invoice is None:
        return "El visor no la trae en este mes"
    if invoice.method == "PPD":
        return f"PPD del {invoice.issued:%d/%m/%Y} sin complemento con pago en este mes"
    if f"{invoice.issued:%Y-%m}" == month:
        return f"PUE del {invoice.issued:%d/%m/%Y} en efectivo: el visor no la suma"
    return f"PUE del {invoice.issued:%d/%m/%Y}: el visor la suma en su mes"


def _visor_items(xmls: list, rows: list[dict], month: str, issued: bool) -> list[taxes.Item]:
    """Las facturas PUE del mes y las PPD con complemento pagado en el mes, como las suma el visor."""

    control = {_text(row["uuid"]).upper(): row for row in rows}
    invoices = {xml.uuid: xml for xml in xmls if xml.kind == "I"}

    def vat_of(uuid: str) -> tuple[Decimal, Decimal, str, str]:
        if xml := invoices.get(uuid):
            return ((sum((line[3] for line in xml.vat), ZERO) * xml.rate).quantize(CENT), xml.total * xml.rate, xml.series + xml.folio,
                    xml.receiver_name if issued else xml.issuer_name)
        row = control.get(uuid)
        if row is None:
            return ZERO, ZERO, "", ""
        return ((amount(row["iva 16%"]) or ZERO) + (amount(row["iva 8%"]) or ZERO), amount(row["total mxn"]) or ZERO, _text(row["folio"]),
                _text(row["nombre receptor" if issued else "nombre emisor"]))

    items: dict[str, taxes.Item] = {}
    for xml in xmls:
        cash = xml.form == CASH and not issued  # el visor de recibidos no suma las pagadas en efectivo
        if xml.kind == "I" and xml.method == "PUE" and not cash and xml.issued and f"{xml.issued:%Y-%m}" == month:
            vat, _, folio, name = vat_of(xml.uuid)
            if vat:
                settled = "con pago registrado" if diot._policy(control.get(xml.uuid, {}).get("poliza pago")) else "sin pago registrado"
                items[xml.uuid] = taxes.Item(folio, xml.uuid, name, vat, (xml.issued, f"Factura PUE del {xml.issued:%d/%m/%Y}, {settled}"))
        for line in xml.payments if xml.kind == "P" else ():
            if f"{line.day:%Y-%m}" != month:
                continue
            for uuid, paid in line.documents:
                vat, total, folio, name = vat_of(uuid)
                share = (vat * min(paid / total, Decimal(1))).quantize(CENT) if total else ZERO
                if share and uuid in items:
                    items[uuid].amount += share
                elif share:
                    items[uuid] = taxes.Item(folio, uuid, name, share,
                                             (line.day, f"Complemento {xml.series}{xml.folio} con pago del {line.day:%d/%m/%Y}"))
    return list(items.values())


# ----------------------------------------------------------------------
# Lectura
# ----------------------------------------------------------------------


def prepare(base: Path | str, rfc: str, until: date, bank_file: Path | str, company: str, cache: xml_review.Cache,
            progress: Callable[[str], None] = lambda _: None) -> Preview:
    """Lee el Excel de Bancos y los XML. Puede tardar: no llamar desde la ventana."""

    base, rfc = Path(base), rfc.upper()
    if str(until.year) not in Path(bank_file).stem:
        raise ValueError(f"no hay Excel de Bancos de {until.year}; el más cercano es {Path(bank_file).name}.")
    progress("Leyendo el Excel de Bancos…")
    books = read_books(bank_file, company)
    years = {until.year, int(_previous(f"{until:%Y-%m}", BACK)[:4])}
    xmls, cancelled = {}, {}
    for side in ("Recibidos", "Emitidos"):
        progress(f"Leyendo los XML {side.lower()}…")
        files = xml_review.read_folder(base / side / rfc, rfc, years, cache, side == "Emitidos", progress)
        # Un emitido guardado por error en Recibidos no es una factura por pagar, ni al revés.
        xmls[side] = list({xml.uuid: xml for _, xml, _ in files if xml.uuid and not xml.problem
                           and (xml.receiver if side == "Recibidos" else xml.issuer) == rfc}.values())
        _, metadata = saved_metadata(metadata_folder(base, side, rfc))
        cancelled[side] = {uuid for uuid, row in metadata.items() if str(row.get("Estatus", "")).strip() == "0"}
        cancelled[side] |= {xml.uuid for _, xml, _ in files if xml.cancelled_notice}
    progress("Cruzando el banco con las facturas…")
    return build(rfc, until, books, xmls["Recibidos"], xmls["Emitidos"], cancelled)


# ----------------------------------------------------------------------
# Lo marcado por el contador
# ----------------------------------------------------------------------


def _marks_file(folder: Path, month: str) -> Path:
    return folder / month / "previo.json"


def save_marks(folder: Path, month: str, marked: Iterable[str]) -> None:
    diot._write_json(_marks_file(folder, month), {"marcadas": sorted(marked)})


def load_marks(folder: Path, month: str) -> set[str]:
    return set(diot._read_json(_marks_file(folder, month)).get("marcadas", ()))


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------


def write_excel(result: Preview, marked: Iterable[str], output: Path | str) -> Path:
    output, marked = Path(output), set(marked)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()

    def page(title: str, titles: list[str], widths: list[int], rows: Iterable[Iterable]):
        sheet = book.create_sheet(title)
        diot._header(sheet, titles, dict(enumerate(widths, start=1)))
        for row in rows:
            sheet.append(list(row))
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, Decimal):
                    cell.number_format = MONEY
                elif isinstance(cell.value, date):
                    cell.number_format = "dd/mm/yyyy"
        sheet.auto_filter.ref = sheet.dimensions
        return sheet

    lines = result.lines()
    extra = [(f"Cierre estimado con lo marcado ({len(marked)})", result.projected(marked), "Por cobrar y por pagar que se marcaron", True)] if marked else []
    sheet = page("Resumen", ["Concepto", "Importe", "De dónde sale"], [58, 18, 60], [line[:3] for line in (*lines, *extra)])
    for number, line in enumerate((*lines, *extra), start=2):
        if line[3]:
            for cell in sheet[number]:
                cell.font = BOLD
    for text in result.warnings:
        sheet.append(["Aviso", None, text])
    page("Por día", ["Día", "IVA cobrado", "IVA acreditable", "Acumulado por pagar"], [14, 18, 18, 22], result.days())
    for title, items in (("Por cobrar", result.receivable), ("Por pagar", result.payable)):
        page(title, ["Marcada", "Fecha", "Cliente" if title == "Por cobrar" else "Proveedor", "Factura", "Método", "Total", "Pendiente", "IVA"],
             [10, 13, 48, 22, 10, 16, 16, 16],
             [("Sí" if one.uuid in marked else "", one.day, one.name, one.folio, one.method, one.total, one.pending, one.pending_vat) for one in items])
    if result.visor:
        page("Contra el visor", ["Concepto", "Visor del SAT", "XML como el visor", "Previo", "Previo - visor"], [24, 18, 20, 18, 18],
             [(one.concept, one.visor, one.xml, one.preview, one.preview - one.visor) for one in result.visor])
        page("Diferencias con el visor", ["Concepto", "Dónde está", "Fecha", "Póliza o factura", "Nombre", "Previo - visor", "Detalle"],
             [18, 20, 13, 24, 56, 16, 70],
             [(one.concept, item.side, item.day, item.reference, item.name, item.vat, item.detail) for one in result.visor for item in one.differences])
    for title, items in (("Cobrado con póliza", result.charged), ("Acreditable con póliza", result.credited)):
        page(title, ["Fecha", "Póliza", "Factura", "Descripción", "IVA"], [13, 12, 24, 60, 16],
             [(one.day, one.reference, one.detail, one.name, one.vat) for one in items])
    page("Cobros sin póliza", ["Fecha", "Factura", "Cliente", "Cobrado", "IVA", "De dónde sale"], [13, 18, 48, 16, 16, 44],
         [(one.day, one.reference, one.name, one.amount, one.vat, one.detail) for one in result.collected])
    page("Público en general", ["Renglón Bancos", "Fecha", "Depósito", "Importe"], [12, 13, 110, 16],
         [(one.row, one.day, one.text, one.amount) for one in result.public])
    page("Pagos sin póliza", ["Renglón Bancos", "Fecha de pago", "Proveedor", "Factura", "Pagado", "IVA", "Cómo coincide"], [12, 14, 48, 28, 16, 16, 34],
         [(one.row, one.day, one.name, one.folios, one.amount, one.vat, one.detail) for one in result.paid])
    page("Pagos por revisar", ["Situación", "Renglón Bancos", "Fecha", "Importe", "Factura posible", "IVA posible", "Detalle", "Descripción del banco"],
         [16, 12, 13, 16, 40, 14, 80, 120],
         [(one.kind, one.row, one.day, one.amount, " ".join(filter(None, (one.name, one.folios))), one.possible, one.detail, one.text) for one in result.unsettled])
    page("Depósitos por revisar", ["Situación", "Renglón Bancos", "Fecha", "Importe", "Detalle", "Descripción del banco"], [16, 12, 13, 16, 66, 120],
         [(one.kind, one.row, one.day, one.amount, one.detail, one.text) for one in result.deposits])
    book.remove(book["Sheet"])
    book.save(output)
    return output

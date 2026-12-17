"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/efos_69b.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Cruce contra las listas del artículo 69-B del CFF (operaciones
    inexistentes) y 69-B Bis (transmisión indebida de pérdidas fiscales).

    Revisa las empresas propias y los proveedores (emisores de los XML
    recibidos del periodo). Las listas se descargan de los datos abiertos
    del SAT; si no hay internet se usa la última copia guardada.
===============================================================================
"""

from __future__ import annotations

import csv
import io
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import requests
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

SOURCES = {
    "69-B": (
        "https://wu1agsprosta001.blob.core.windows.net/agsc-publicaciones/Datos_abiertos/"
        "Documents_AGAFF/Listado_completo_69-B.csv",
        "Listado_completo_69-B.csv",
    ),
    "69-B Bis": (
        "https://wu1agsprosta001.blob.core.windows.net/agsc-publicaciones/Datos_abiertos/"
        "Documents_AGGC/Listado_69_B_Bis_Completo.csv",
        "Listado_69_B_Bis_Completo.csv",
    ),
}
TIMEOUT = (15, 120)
MIN_XML_BYTES = 600  # DM4 deja archivos .xml de ~300 bytes que no son CFDI

# Del más grave al menos grave, para ordenar y colorear.
SEVERITY = {"Definitivo": 0, "Presunto": 1, "Sentencia Favorable": 2, "Desvirtuado": 3}
COLORS = {
    "Definitivo": ("FEE2E2", "B91C1C"),
    "Presunto": ("FEF3C7", "B45309"),
    "Sentencia Favorable": ("DCFCE7", "15803D"),
    "Desvirtuado": ("DCFCE7", "15803D"),
}
NONE = "Sin situación"

_ROOT = re.compile(rb"<(?:\w+:)?Comprobante\b([^>]*)>", re.S)
_ISSUER = re.compile(rb"<(?:\w+:)?Emisor\b([^>]*)>", re.S)
_RECEIVER = re.compile(rb"<(?:\w+:)?Receptor\b([^>]*)>", re.S)
_STAMP = re.compile(rb"<(?:\w+:)?TimbreFiscalDigital\b([^>]*)>", re.S)
_ATTR = re.compile(rb'([\w:]+)\s*=\s*"([^"]*)"')


# ----------------------------------------------------------------------
# Listas del SAT
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Listed:
    rfc: str
    name: str
    status: str
    article: str
    dates: dict[str, str] = field(default_factory=dict)
    """Columnas «Publicación …» de la lista (dd/mm/aaaa), en su orden."""

    def published(self, word: str) -> str:
        """Publicación en el DOF del estado indicado (presunto, definitivo…), o en la página del SAT."""

        for key in (f"Publicación DOF {word}", f"Publicación página SAT {word}"):
            for name, value in self.dates.items():
                if name.lower().startswith(key.lower()) and value:
                    return value
        return ""


@dataclass(slots=True)
class SatList:
    article: str
    updated: str = ""
    """Texto «Información actualizada al …» de la lista."""
    rows: dict[str, Listed] = field(default_factory=dict)
    source: Path | None = None
    downloaded: bool = False


def parse_list(content: bytes, article: str) -> SatList:
    text = content.decode("utf-8") if content.startswith(b"\xef\xbb\xbf") else content.decode("latin-1")
    text = text.lstrip("﻿")
    rows = list(csv.reader(io.StringIO(text)))
    result = SatList(article)
    for row in rows[:3]:
        first = (row[0] if row else "").strip()
        found = re.search(r"actualizada al ([^;,.]+)", first, re.I)
        if found:
            result.updated = found.group(1).strip()
            break
    try:
        start = next(i for i, row in enumerate(rows) if any(c.strip().upper() == "RFC" for c in row))
    except StopIteration as error:
        raise ValueError(f"La lista {article} no tiene la columna RFC.") from error
    header = [c.strip() for c in rows[start]]
    rfc_at = next(i for i, c in enumerate(header) if c.upper() == "RFC")
    name_at = next((i for i, c in enumerate(header) if c.lower().startswith("nombre")), rfc_at + 1)
    status_at = next((i for i, c in enumerate(header) if "situaci" in c.lower()), None)
    date_columns = [(i, c) for i, c in enumerate(header) if c.lower().startswith("publicaci")]
    for row in rows[start + 1:]:
        if len(row) <= rfc_at:
            continue
        rfc = row[rfc_at].strip().upper()
        if not rfc or len(rfc) < 12:
            continue
        status = row[status_at].strip() if status_at is not None and len(row) > status_at else ""
        result.rows[rfc] = Listed(
            rfc=rfc,
            name=" ".join(row[name_at].split()) if len(row) > name_at else "",
            status=status.title() if status else "",
            article=article,
            dates={name: row[i].strip() for i, name in date_columns if len(row) > i},
        )
    return result


def load_lists(folder: Path, download: bool = True) -> tuple[list[SatList], list[str]]:
    """
    Descarga las listas del SAT a `folder` y las lee. Si la descarga falla
    se usa la copia guardada (avisando); si no hay copia, error.
    """

    folder.mkdir(parents=True, exist_ok=True)
    lists, notes = [], []
    for article, (url, file_name) in SOURCES.items():
        target = folder / file_name
        downloaded = False
        if download:
            try:
                response = requests.get(url, timeout=TIMEOUT)
                response.raise_for_status()
                parse_list(response.content, article)  # que sea una lista válida antes de guardarla
                target.write_bytes(response.content)
                downloaded = True
            except (requests.RequestException, ValueError) as error:
                notes.append(f"No se pudo descargar la lista {article} del SAT ({error.__class__.__name__}).")
        if not target.exists():
            raise ValueError(
                f"No hay copia de la lista {article}. Revise la conexión a internet e intente de nuevo."
            )
        if not downloaded and download:
            notes.append(
                f"Se usó la copia guardada de la lista {article} "
                f"({datetime.fromtimestamp(target.stat().st_mtime):%d/%m/%Y})."
            )
        result = parse_list(target.read_bytes(), article)
        result.source, result.downloaded = target, downloaded
        lists.append(result)
    return lists, notes


def find(lists: list[SatList], rfc: str) -> list[Listed]:
    """Todas las apariciones de un RFC en las listas (puede estar en ambas)."""

    rfc = rfc.strip().upper()
    return [item.rows[rfc] for item in lists if rfc in item.rows]


# ----------------------------------------------------------------------
# XML recibidos
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Invoice:
    company: str
    uuid: str
    issued: datetime | None
    issuer_rfc: str
    issuer_name: str
    kind: str
    total: float
    currency: str
    total_mxn: float
    file: Path


def _attributes(raw: bytes) -> dict[str, str]:
    return {
        key.decode().split(":")[-1]: value.decode("utf-8", "replace")
        for key, value in _ATTR.findall(raw)
    }


def read_invoice(path: Path, company: str) -> Invoice | None:
    content = path.read_bytes()
    root = _ROOT.search(content)
    issuer = _ISSUER.search(content)
    if not root or not issuer:
        return None
    head = _attributes(root.group(1))
    who = _attributes(issuer.group(1))
    stamp = _STAMP.search(content)
    uuid = _attributes(stamp.group(1)).get("UUID", "").upper() if stamp else ""
    try:
        issued = datetime.fromisoformat(head.get("Fecha", "")[:19])
    except ValueError:
        issued = None

    def number(value: str, default: float = 0.0) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    total = number(head.get("Total"))
    currency = head.get("Moneda", "MXN") or "MXN"
    rate = number(head.get("TipoCambio"), 1.0) if currency not in ("MXN", "XXX") else 1.0
    return Invoice(
        company=company,
        uuid=uuid or path.stem.upper(),
        issued=issued,
        issuer_rfc=who.get("Rfc", "").strip().upper(),
        issuer_name=" ".join(who.get("Nombre", "").split()),
        kind=head.get("TipoDeComprobante", ""),
        total=total,
        currency=currency,
        total_mxn=round(total * rate, 2),
        file=path,
    )


def received_files(base: Path, rfc: str, start: date, end: date) -> list[Path]:
    """XML recibidos de los meses del periodo (sin subcarpetas «Error»)."""

    folder = base / "Recibidos" / rfc
    if not folder.is_dir():
        return []
    first, last = f"{start:%Y-%m}", f"{end:%Y-%m}"
    files = []
    for child in folder.iterdir():
        name = child.name
        if child.is_dir() and len(name) == 7 and name[4] == "-" and first <= name <= last:
            files.extend(
                path for path in child.glob("*")
                if path.suffix.lower() == ".xml" and path.stat().st_size >= MIN_XML_BYTES
            )
    return sorted(files)


# ----------------------------------------------------------------------
# Cruce
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Supplier:
    company: str
    rfc: str
    name: str
    invoices: list[Invoice] = field(default_factory=list)
    listed: list[Listed] = field(default_factory=list)

    @property
    def status(self) -> str:
        if not self.listed:
            return NONE
        return " / ".join(f"{item.status} ({item.article})" for item in self.listed)

    @property
    def worst(self) -> str:
        if not self.listed:
            return NONE
        return min((item.status for item in self.listed), key=lambda s: SEVERITY.get(s, 9))

    @property
    def total_mxn(self) -> float:
        return round(sum(item.total_mxn for item in self.invoices), 2)

    def after_presumption(self) -> int:
        """CFDI con fecha desde la publicación en el DOF como presunto (69-B)."""

        published = next((item.published("presunto") for item in self.listed if item.article == "69-B"), "")
        try:
            limit = datetime.strptime(published, "%d/%m/%Y")
        except ValueError:
            return 0
        return sum(1 for item in self.invoices if item.issued and item.issued >= limit)


@dataclass(slots=True)
class CheckResult:
    lists: list[SatList]
    notes: list[str]
    companies: list[tuple[str, str, list[Listed]]] = field(default_factory=list)
    suppliers: list[Supplier] = field(default_factory=list)
    xml_count: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)

    @property
    def flagged(self) -> list[Supplier]:
        return [item for item in self.suppliers if item.listed]


def check(
    base: Path | str,
    companies: list[tuple[str, str]],
    start: date,
    end: date,
    lists: list[SatList],
    notes: list[str] | None = None,
) -> CheckResult:
    """`companies`: (RFC, nombre) de las empresas a revisar."""

    base = Path(base)
    result = CheckResult(lists, list(notes or []))
    for rfc, name in companies:
        result.companies.append((rfc, name, find(lists, rfc)))
        suppliers: dict[str, Supplier] = {}
        seen: set[str] = set()
        files = received_files(base, rfc, start, end)

        def read(path: Path, company: str = rfc):
            try:
                return path, read_invoice(path, company), None
            except OSError as error:
                return path, None, error

        # Abrir archivos en Windows es lento (antivirus, disco): en paralelo
        # se leen varias veces más rápido.
        with ThreadPoolExecutor(max_workers=16) as pool:
            readings = list(pool.map(read, files))
        for path, invoice, error in readings:
            result.xml_count += 1
            if error is not None:
                result.errors.append((str(path), str(error)))
                continue
            if invoice is None or not invoice.issuer_rfc or invoice.uuid in seen:
                continue
            if invoice.issued and not (start <= invoice.issued.date() <= end):
                continue
            seen.add(invoice.uuid)
            supplier = suppliers.get(invoice.issuer_rfc)
            if supplier is None:
                supplier = suppliers[invoice.issuer_rfc] = Supplier(
                    rfc, invoice.issuer_rfc, invoice.issuer_name, listed=find(lists, invoice.issuer_rfc)
                )
            supplier.invoices.append(invoice)
        result.suppliers.extend(suppliers.values())
    result.suppliers.sort(key=lambda s: (SEVERITY.get(s.worst, 9), s.company, -s.total_mxn))
    return result


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------

_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")


def _header(sheet, widths: list[int]) -> None:
    for cell in sheet[1]:
        cell.fill = _HEADER_FILL
        cell.font = Font(color="FFFFFF", bold=True)
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[sheet.cell(1, index).column_letter].width = width
    sheet.freeze_panes = "A2"
    if sheet.max_row > 1:
        sheet.auto_filter.ref = sheet.dimensions


def _paint(cell, status: str) -> None:
    colors = COLORS.get(status)
    if colors:
        cell.fill = PatternFill(start_color=colors[0], end_color=colors[0], fill_type="solid")
        cell.font = Font(color=colors[1], bold=True)


def _day(value: datetime | None):
    return value if value else ""


def write_excel(result: CheckResult, start: date, end: date, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()

    sheet = book.active
    sheet.title = "Resumen"
    sheet.append(["Concepto", "Valor"])
    sheet.append(["Periodo de los XML", f"{start:%d/%m/%Y} al {end:%d/%m/%Y}"])
    for item in result.lists:
        origin = "descargada hoy del SAT" if item.downloaded else "copia guardada"
        sheet.append([f"Lista {item.article}", f"Actualizada al {item.updated or '¿?'} ({origin}); "
                                               f"{len(item.rows):,} RFC"])
    for note in result.notes:
        sheet.append(["Aviso", note])
    sheet.append(["XML recibidos leídos", result.xml_count])
    sheet.append([])
    sheet.append(["Empresa", "Situación en las listas"])
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True)
    for rfc, name, listed in result.companies:
        status = " / ".join(f"{item.status} ({item.article})" for item in listed) or NONE
        sheet.append([f"{rfc} {name}", status])
        if listed:
            _paint(sheet.cell(sheet.max_row, 2), min((i.status for i in listed), key=lambda s: SEVERITY.get(s, 9)))
    sheet.append([])
    sheet.append(["Proveedores por empresa", "Revisados · en lista (Definitivo / Presunto / Sentencia favorable / Desvirtuado)"])
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True)
    for rfc, name, _listed in result.companies:
        mine = [s for s in result.suppliers if s.company == rfc]
        counts = {status: sum(1 for s in mine if s.worst == status) for status in SEVERITY}
        sheet.append([
            f"{rfc} {name}",
            f"{len(mine):,} revisados · {sum(counts.values()):,} en lista "
            f"({counts['Definitivo']} / {counts['Presunto']} / {counts['Sentencia Favorable']} / {counts['Desvirtuado']})",
        ])
    _header(sheet, [44, 110])
    sheet.auto_filter.ref = None

    columns = [
        "Empresa", "RFC proveedor", "Nombre", "Situación", "Lista", "Publicación DOF presunto",
        "Publicación DOF definitivo", "Publicación DOF desvirtuado", "Publicación DOF sentencia favorable",
        "CFDI", "CFDI desde publicación como presunto", "Total MXN", "Primer CFDI", "Último CFDI",
    ]
    sheet = book.create_sheet("Proveedores en lista")
    sheet.append(columns)
    for supplier in result.flagged:
        for listed in supplier.listed:
            dates = [item.issued for item in supplier.invoices if item.issued]
            sheet.append([
                supplier.company, supplier.rfc, supplier.name or listed.name, listed.status, listed.article,
                listed.published("presunto"), listed.published("definitivo"),
                listed.published("desvirtuado"), listed.published("sentencia"),
                len(supplier.invoices), supplier.after_presumption() if listed.article == "69-B" else "",
                supplier.total_mxn, _day(min(dates, default=None)), _day(max(dates, default=None)),
            ])
            _paint(sheet.cell(sheet.max_row, 4), listed.status)
    for cells in sheet.iter_rows(min_row=2):
        cells[11].number_format = "#,##0.00"
        cells[12].number_format = cells[13].number_format = "dd/mm/yyyy"
    _header(sheet, [14, 15, 40, 18, 9, 14, 14, 14, 14, 7, 14, 15, 12, 12])

    sheet = book.create_sheet("CFDI de proveedores en lista")
    sheet.append(["Empresa", "UUID", "Fecha", "RFC proveedor", "Nombre", "Tipo", "Total", "Moneda",
                  "Total MXN", "Situación", "Archivo"])
    for supplier in result.flagged:
        for item in sorted(supplier.invoices, key=lambda i: i.issued or datetime.min):
            sheet.append([
                item.company, item.uuid, _day(item.issued), item.issuer_rfc, item.issuer_name, item.kind,
                item.total, item.currency, item.total_mxn, supplier.status, str(item.file),
            ])
            _paint(sheet.cell(sheet.max_row, 10), supplier.worst)
    for cells in sheet.iter_rows(min_row=2):
        cells[2].number_format = "dd/mm/yyyy hh:mm"
        cells[6].number_format = cells[8].number_format = "#,##0.00"
    _header(sheet, [14, 38, 16, 15, 40, 6, 14, 8, 14, 26, 60])

    sheet = book.create_sheet("Proveedores revisados")
    sheet.append(["Empresa", "RFC proveedor", "Nombre", "Situación", "CFDI", "Total MXN"])
    for supplier in result.suppliers:
        sheet.append([supplier.company, supplier.rfc, supplier.name, supplier.status,
                      len(supplier.invoices), supplier.total_mxn])
        _paint(sheet.cell(sheet.max_row, 4), supplier.worst)
    for cells in sheet.iter_rows(min_row=2):
        cells[5].number_format = "#,##0.00"
    _header(sheet, [14, 15, 44, 30, 8, 16])

    book.save(output)
    book.close()
    return output

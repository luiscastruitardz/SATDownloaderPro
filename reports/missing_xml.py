"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/missing_xml.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    XML faltantes: cruza la metadata guardada de una empresa (todas sus
    metadatas de Recibidos y Emitidos, sin repetir folios; la más reciente
    manda) contra los XML descargados y lista los folios del periodo que
    están en la metadata y no tienen su XML, separados en vigentes y
    cancelados. También cuenta los XML del periodo que no aparecen en la
    metadata.
===============================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from reports.metadata_excel import HEADER_ALIASES, read_metadata

DIRECTIONS = ("Recibidos", "Emitidos")
SHARED = "Consulta"
"""Carpeta con la información del administrador para los equipos de pólizas (core/consultation.py)."""

_UUID_NAME = re.compile(r"^[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}$")
_UUID_ATTR = re.compile(rb'UUID\s*=\s*["\']([0-9A-Fa-f-]{36})["\']')

TYPES = {"I": "Ingreso", "E": "Egreso", "N": "Nómina", "P": "Pago", "T": "Traslado"}
MONTH_NAMES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
               "Septiembre", "Octubre", "Noviembre", "Diciembre"]

COLUMNS = [
    "Uuid", "RfcEmisor", "NombreEmisor", "RfcReceptor", "NombreReceptor", "FechaEmision",
    "Monto", "EfectoComprobante", "Estatus", "FechaCancelacion",
]


@dataclass(slots=True)
class SideResult:
    direction: str
    metadata_files: int = 0
    in_metadata: int = 0
    first: str = ""
    last: str = ""
    downloaded: int = 0
    missing: list[dict] = field(default_factory=list)
    without_metadata: list[Path] = field(default_factory=list)

    @property
    def missing_valid(self) -> list[dict]:
        return [row for row in self.missing if str(row.get("Estatus", "")).strip() == "1"]

    @property
    def missing_cancelled(self) -> list[dict]:
        return [row for row in self.missing if str(row.get("Estatus", "")).strip() != "1"]


def _day(value: str) -> date | None:
    try:
        return datetime.fromisoformat(str(value).strip()[:19]).date()
    except ValueError:
        return None


def _when(value: str) -> datetime | str:
    try:
        return datetime.fromisoformat(str(value).strip()[:19])
    except ValueError:
        return ""


def xml_uuid(path: Path) -> str:
    """Folio de un XML: su nombre si es un folio, si no el del timbre."""

    if _UUID_NAME.match(path.stem):
        return path.stem.upper()
    try:
        content = path.read_bytes()
    except OSError:
        return ""
    start = content.find(b"TimbreFiscalDigital")
    found = _UUID_ATTR.search(content, start) if start >= 0 else None
    return found.group(1).decode().upper() if found else ""


def downloaded_xml(folder: Path) -> dict[str, Path]:
    """Folios de los XML descargados (sin las subcarpetas «Error»)."""

    found: dict[str, Path] = {}
    if not folder.is_dir():
        return found
    for path in folder.rglob("*"):
        if path.suffix.lower() != ".xml" or "Error" in path.relative_to(folder).parts:
            continue
        uuid = xml_uuid(path)
        if uuid:
            found.setdefault(uuid, path)
    return found


def metadata_folder(base: Path, direction: str, rfc: str) -> Path:
    """La metadata de la empresa; los equipos de pólizas solo tienen la copia de Consulta."""

    own = base / f"{direction}Metadata" / rfc
    return own if own.is_dir() else base / SHARED / f"{direction}Metadata" / rfc


def saved_metadata(folder: Path) -> tuple[int, dict[str, dict]]:
    """Todas las metadatas guardadas, sin repetir folios (la más reciente manda)."""

    if not folder.is_dir():
        return 0, {}
    files = sorted(folder.rglob("*.txt"), key=lambda path: path.stat().st_mtime)
    rows: dict[str, dict] = {}
    used = 0
    for path in files:
        try:
            header, data = read_metadata(path)
        except (OSError, ValueError):
            continue
        used += 1
        header = [HEADER_ALIASES.get(name, name) for name in header]
        for values in data:
            row = dict(zip(header, values))
            uuid = str(row.get("Uuid", "")).strip().upper()
            if uuid:
                rows[uuid] = row
    return used, rows


def check_side(base: Path, rfc: str, direction: str, start: date, end: date) -> SideResult:
    result = SideResult(direction)
    result.metadata_files, metadata = saved_metadata(metadata_folder(base, direction, rfc))
    in_period = {
        uuid: row for uuid, row in metadata.items()
        if (day := _day(row.get("FechaEmision", ""))) and start <= day <= end
    }
    result.in_metadata = len(in_period)
    if in_period:
        dates = sorted(row["FechaEmision"] for row in in_period.values())
        result.first, result.last = dates[0][:10], dates[-1][:10]

    downloaded = downloaded_xml(base / direction / rfc)
    result.missing = sorted(
        (row for uuid, row in in_period.items() if uuid not in downloaded),
        key=lambda row: row.get("FechaEmision", ""),
    )

    # XML del periodo que la metadata no trae: solo donde la metadata cubre
    # (meses entre su primera y su última fecha), para no acusar meses sin metadata.
    if in_period:
        first_month, last_month = result.first[:7], result.last[:7]
        for uuid, path in downloaded.items():
            month = path.parent.name
            if (
                uuid not in metadata
                and first_month <= month <= last_month
                and f"{start:%Y-%m}" <= month <= f"{end:%Y-%m}"
            ):
                result.without_metadata.append(path)
        result.downloaded = sum(1 for uuid in in_period if uuid in downloaded)
    result.without_metadata.sort()
    return result


@dataclass(slots=True)
class MonthCheck:
    """Validación de un mes: CFDI vigentes en la metadata y cuántos no tienen XML."""

    valid: int = 0
    missing: int = 0


def month_checks(base: Path | str, rfc: str, months: list[str]) -> dict[tuple[str, str], MonthCheck]:
    """
    (lado, "AAAA-MM") -> MonthCheck, solo con CFDI vigentes (sin cancelados).
    Un mes sin folios vigentes en la metadata no aparece.
    """

    base = Path(base)
    wanted = set(months)
    checks: dict[tuple[str, str], MonthCheck] = {}
    for direction in DIRECTIONS:
        _, metadata = saved_metadata(metadata_folder(base, direction, rfc))
        downloaded = None
        for uuid, row in metadata.items():
            month = str(row.get("FechaEmision", ""))[:7]
            if month not in wanted or str(row.get("Estatus", "")).strip() != "1":
                continue
            if downloaded is None:
                downloaded = downloaded_xml(base / direction / rfc)
            entry = checks.setdefault((direction, month), MonthCheck())
            entry.valid += 1
            if uuid not in downloaded:
                entry.missing += 1
    return checks


def check_missing(base: Path | str, rfc: str, start: date, end: date) -> list[SideResult]:
    return [check_side(Path(base), rfc, direction, start, end) for direction in DIRECTIONS]


def _header(sheet, widths) -> None:
    fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    for cell in sheet[1]:
        cell.fill = fill
        cell.font = Font(color="FFFFFF", bold=True)
    for letter, width in zip("ABCDEFGHIJKL", widths):
        sheet.column_dimensions[letter].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def month_summary(results: list[SideResult]) -> list[list]:
    """
    Faltantes por mes y tipo: un renglón por mes y Recibidos/Emitidos con los
    vigentes de cada tipo de comprobante, su total y monto, y los cancelados.
    """

    table: dict[tuple[str, str], dict] = {}
    for item in results:
        for row in item.missing:
            month = str(row.get("FechaEmision", ""))[:7]
            entry = table.setdefault(
                (month, item.direction),
                {"types": dict.fromkeys(TYPES.values(), 0), "valid": 0, "amount": 0.0, "cancelled": 0},
            )
            if str(row.get("Estatus", "")).strip() != "1":
                entry["cancelled"] += 1
                continue
            kind = TYPES.get(str(row.get("EfectoComprobante", "")).strip().upper())
            if kind:
                entry["types"][kind] += 1
            entry["valid"] += 1
            try:
                entry["amount"] += float(row.get("Monto") or 0)
            except ValueError:
                pass

    order = {name: number for number, name in enumerate(DIRECTIONS)}
    lines = []
    for (month, direction), entry in sorted(table.items(), key=lambda item: (item[0][0], order[item[0][1]])):
        try:
            label = f"{MONTH_NAMES[int(month[5:7]) - 1]} {month[:4]}"
        except (ValueError, IndexError):
            label = month
        lines.append(
            [label, direction, *entry["types"].values(), entry["valid"], round(entry["amount"], 2), entry["cancelled"]]
        )
    return lines


def _write_month_summary(book, results: list[SideResult]) -> None:
    sheet = book.create_sheet("Faltantes por mes", 1)
    header = ["Mes", "Tipo", *TYPES.values(), "Total vigentes", "Monto vigentes", "Cancelados"]
    sheet.append(header)
    lines = month_summary(results)
    for line in lines:
        sheet.append(line)
    if lines:
        last = len(lines) + 1
        total = ["Total", ""]
        for column in range(3, len(header) + 1):
            letter = sheet.cell(1, column).column_letter
            total.append(f"=SUBTOTAL(109,{letter}2:{letter}{last})")
        sheet.append(total)
        for cell in sheet[last + 1]:
            cell.font = Font(bold=True)
    money = header.index("Monto vigentes") + 1
    for cells in sheet.iter_rows(min_row=2):
        cells[money - 1].number_format = "#,##0.00"
        for cell in cells[2:]:
            if cell.column != money:
                cell.number_format = "#,##0"
    _header(sheet, [16, 12, 10, 10, 10, 10, 10, 15, 18, 12])
    if lines:
        sheet.auto_filter.ref = f"A1:J{len(lines) + 1}"


def write_excel(results: list[SideResult], output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    sheet = book.active
    sheet.title = "Resumen"
    sheet.append([
        "Tipo", "Archivos de metadata", "Folios en metadata (periodo)", "Desde", "Hasta",
        "Con XML", "Faltan vigentes", "Faltan cancelados", "XML sin metadata",
    ])
    for item in results:
        sheet.append([
            item.direction, item.metadata_files, item.in_metadata, item.first, item.last,
            item.downloaded, len(item.missing_valid), len(item.missing_cancelled),
            len(item.without_metadata),
        ])
    _header(sheet, [12, 20, 26, 12, 12, 12, 16, 18, 18])
    _write_month_summary(book, results)

    for item in results:
        sheet = book.create_sheet(f"Faltan {item.direction}")
        sheet.append(COLUMNS + ["Situación"])
        for row in item.missing:
            status = str(row.get("Estatus", "")).strip()
            try:
                amount = float(row.get("Monto") or 0)
            except ValueError:
                amount = row.get("Monto")
            sheet.append([
                row.get("Uuid", ""), row.get("RfcEmisor", ""), row.get("NombreEmisor", ""),
                row.get("RfcReceptor", ""), row.get("NombreReceptor", ""),
                _when(row.get("FechaEmision", "")), amount, row.get("EfectoComprobante", ""),
                int(status) if status.isdigit() else status, _when(row.get("FechaCancelacion", "")),
                "Vigente" if status == "1" else "Cancelado",
            ])
        for cells in sheet.iter_rows(min_row=2):
            cells[5].number_format = cells[9].number_format = "dd/mm/yyyy hh:mm"
            cells[6].number_format = "#,##0.00"
        _header(sheet, [38, 15, 40, 15, 40, 17, 14, 10, 8, 17, 12])

    if any(item.without_metadata for item in results):
        sheet = book.create_sheet("XML sin metadata")
        sheet.append(["Tipo", "Archivo"])
        for item in results:
            for path in item.without_metadata:
                sheet.append([item.direction, str(path)])
        _header(sheet, [12, 100])

    book.save(output)
    book.close()
    return output

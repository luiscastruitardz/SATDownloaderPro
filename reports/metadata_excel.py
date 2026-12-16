"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/metadata_excel.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Excel de un archivo de metadata del SAT: el texto separado por «~» en
    columnas, con los mismos encabezados del archivo. Incluye vigentes y
    cancelados tal como vienen. Monto queda como número y las fechas como
    fechas para poder filtrar y sumar.
===============================================================================
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

SEPARATOR = "~"
DATE_COLUMNS = {"FechaEmision", "FechaCertificacionSat", "FechaCancelacion"}
NUMBER_COLUMNS = {"Monto"}
INTEGER_COLUMNS = {"Estatus"}
WIDTHS = {
    "Uuid": 40, "RfcEmisor": 16, "NombreEmisor": 30, "RfcReceptor": 16,
    "NombreReceptor": 30, "RfcPac": 16, "PacCertifico": 16, "FechaEmision": 17,
    "FechaCertificacionSat": 17, "Monto": 14, "EfectoComprobante": 8, "Estatus": 8,
    "FechaCancelacion": 17,
}


def _value(column: str, text: str):
    text = text.strip()
    if not text:
        return ""
    if column in INTEGER_COLUMNS and text.isdigit():
        return int(text)
    if column in NUMBER_COLUMNS:
        try:
            return float(text.replace(",", "").replace("$", ""))
        except ValueError:
            return text
    if column in DATE_COLUMNS:
        for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M:%S"):
            try:
                return datetime.strptime(text, pattern)
            except ValueError:
                continue
    return text


def metadata_to_excel(source: Path | str, output: Path | str | None = None) -> Path:
    """Convierte la metadata (.txt) en un Excel junto a ella (mismo nombre, .xlsx)."""

    source = Path(source)
    output = Path(output) if output else source.with_suffix(".xlsx")

    lines = [
        line for line in source.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        if line.strip()
    ]
    if not lines:
        raise ValueError(f"La metadata {source.name} está vacía.")

    header = [name.strip() for name in lines[0].split(SEPARATOR)]
    book = Workbook()
    sheet = book.active
    sheet.title = "Metadata"
    sheet.sheet_view.showGridLines = False
    sheet.append(header)

    for line in lines[1:]:
        parts = line.split(SEPARATOR)
        # Si un nombre trae «~», lo que sobra se une a la columna de nombre.
        if len(parts) > len(header):
            extra = len(parts) - len(header) + 1
            name_index = header.index("NombreEmisor") if "NombreEmisor" in header else 1
            parts[name_index:name_index + extra] = [SEPARATOR.join(parts[name_index:name_index + extra])]
        parts += [""] * (len(header) - len(parts))
        sheet.append([_value(column, value) for column, value in zip(header, parts)])

    sheet.freeze_panes = "A2"
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for number, column in enumerate(header, start=1):
        sheet.column_dimensions[get_column_letter(number)].width = WIDTHS.get(column, 16)
        if column in DATE_COLUMNS or column in NUMBER_COLUMNS:
            for row in range(2, sheet.max_row + 1):
                sheet.cell(row=row, column=number).number_format = (
                    "dd/mm/yyyy hh:mm" if column in DATE_COLUMNS else "#,##0.00"
                )
    if sheet.max_row > 1:
        table = Table(
            displayName="TablaMetadata",
            ref=f"A1:{get_column_letter(len(header))}{sheet.max_row}",
        )
        table.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=False)
        sheet.add_table(table)

    output.parent.mkdir(parents=True, exist_ok=True)
    book.save(output)
    book.close()
    return output

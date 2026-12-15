"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/payments_excel.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Extrae los complementos de pago (CFDI tipo "P") de una carpeta de XML
    y genera un Excel con un renglón por factura pagada (DoctoRelacionado).

    Lee CFDI 3.3 / 4.0 y Pagos 1.0 / 2.0 sin depender de los namespaces.

    Notas de los datos:
    - "Total" es el Total del comprobante; en un complemento de pago el SAT
      exige que sea 0. El dinero está en "Monto total" e "ImpPagado".
    - "Monto total" es el total de todo el complemento (MontoTotalPagos de
      Pagos 2.0) y se repite en cada renglón: para sumar use "ImpPagado".
      En Pagos 1.0, que no trae ese dato, es la suma de los pagos.
    - Si un pago no relaciona facturas, sale un renglón con su monto en
      "ImpPagado".
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable

from lxml import etree
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

COLUMNS = (
    "XML",
    "Rfc Emisor",
    "Nombre Emisor",
    "Régimen Fiscal Emisor",
    "Rfc Receptor",
    "Nombre Receptor",
    "Fecha Emisión",
    "Tipo",
    "Serie",
    "Folio",
    "Total",
    "UUID",
    "Monto total",
    "Moneda",
    "Tipo Cambio",
    "FormaDePago",
    "FechaPago",
    "Serie2",
    "Folio3",
    "SaldoInsoluto",
    "ImpPagado",
    "ImpSaldoAnt",
    "Parcialidad",
    "MonedaDR",
    "idDocumento",
)

MONEY_COLUMNS = ("Total", "Monto total", "SaldoInsoluto", "ImpPagado", "ImpSaldoAnt")
DATETIME_COLUMNS = ("Fecha Emisión",)
DATE_COLUMNS = ("FechaPago",)

WIDTHS = {
    "XML": 42, "Rfc Emisor": 15, "Nombre Emisor": 35, "Régimen Fiscal Emisor": 12,
    "Rfc Receptor": 15, "Nombre Receptor": 35, "Fecha Emisión": 19, "Tipo": 7,
    "Serie": 10, "Folio": 12, "Total": 14, "UUID": 38, "Monto total": 15,
    "Moneda": 9, "Tipo Cambio": 12, "FormaDePago": 13, "FechaPago": 12,
    "Serie2": 10, "Folio3": 12, "SaldoInsoluto": 15, "ImpPagado": 15,
    "ImpSaldoAnt": 15, "Parcialidad": 11, "MonedaDR": 10, "idDocumento": 38,
}

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)


@dataclass(slots=True)
class PaymentsResult:
    rows: list[dict] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    xml_count: int = 0
    payment_files: int = 0
    skipped_by_date: int = 0
    repeated: int = 0
    """XML repetidos (mismo UUID) que no se volvieron a contar."""


def _local(element) -> str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def _child(element, name: str):
    if element is None:
        return None
    for child in element:
        if _local(child) == name:
            return child
    return None


def _descendants(element, name: str) -> list:
    return [node for node in element.iter() if _local(node) == name]


def _get(element, name: str) -> str:
    return "" if element is None else element.get(name, "").strip()


def _decimal(value: str) -> Decimal | None:
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _datetime(value: str) -> datetime | str:
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return value


def _day(value: str) -> date | str:
    parsed = _datetime(value)
    return parsed.date() if isinstance(parsed, datetime) else parsed


def read_payment_rows(content: bytes, file_name: str) -> list[dict] | None:
    """
    Renglones de un complemento de pago, o None si el XML no es tipo "P".

    Lanza ValueError si el XML no se puede leer.
    """

    try:
        root = etree.fromstring(content, _PARSER)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"XML inválido: {error}") from error

    if _local(root) != "Comprobante":
        raise ValueError("El XML no es un comprobante (CFDI).")

    if _get(root, "TipoDeComprobante").upper() != "P":
        return None

    issuer = _child(root, "Emisor")
    receiver = _child(root, "Receptor")
    stamps = _descendants(root, "TimbreFiscalDigital")

    payments_node = next(iter(_descendants(root, "Pagos")), None)
    payments = _descendants(payments_node, "Pago") if payments_node is not None else []

    totals = _child(payments_node, "Totales") if payments_node is not None else None
    total_payments = _decimal(_get(totals, "MontoTotalPagos"))

    if total_payments is None and payments:
        amounts = [_decimal(_get(p, "Monto")) for p in payments]
        if all(a is not None for a in amounts):
            total_payments = sum(amounts, Decimal("0"))

    common = {
        "XML": file_name,
        "Rfc Emisor": _get(issuer, "Rfc"),
        "Nombre Emisor": _get(issuer, "Nombre"),
        "Régimen Fiscal Emisor": _get(issuer, "RegimenFiscal"),
        "Rfc Receptor": _get(receiver, "Rfc"),
        "Nombre Receptor": _get(receiver, "Nombre"),
        "Fecha Emisión": _datetime(_get(root, "Fecha")),
        "Tipo": _get(root, "TipoDeComprobante"),
        "Serie": _get(root, "Serie"),
        "Folio": _get(root, "Folio"),
        "Total": _decimal(_get(root, "Total")),
        "UUID": _get(stamps[0], "UUID").upper() if stamps else "",
        "Monto total": total_payments,
    }

    rows: list[dict] = []

    for payment in payments:
        payment_data = {
            "Moneda": _get(payment, "MonedaP"),
            "Tipo Cambio": _decimal(_get(payment, "TipoCambioP")) or Decimal("1"),
            "FormaDePago": _get(payment, "FormaDePagoP"),
            # Solo el día: el XML trae la hora, pero para el pago no se usa.
            "FechaPago": _day(_get(payment, "FechaPago")),
        }

        documents = [d for d in payment if _local(d) == "DoctoRelacionado"]

        if not documents:
            rows.append(
                {
                    **common,
                    **payment_data,
                    "Serie2": "", "Folio3": "", "SaldoInsoluto": None,
                    "ImpPagado": _decimal(_get(payment, "Monto")),
                    "ImpSaldoAnt": None, "Parcialidad": None, "MonedaDR": "",
                    "idDocumento": "",
                }
            )
            continue

        for document in documents:
            installment = _get(document, "NumParcialidad")
            rows.append(
                {
                    **common,
                    **payment_data,
                    "Serie2": _get(document, "Serie"),
                    "Folio3": _get(document, "Folio"),
                    "SaldoInsoluto": _decimal(_get(document, "ImpSaldoInsoluto")),
                    "ImpPagado": _decimal(_get(document, "ImpPagado")),
                    "ImpSaldoAnt": _decimal(_get(document, "ImpSaldoAnt")),
                    "Parcialidad": int(installment) if installment.isdigit() else installment or None,
                    "MonedaDR": _get(document, "MonedaDR"),
                    "idDocumento": _get(document, "IdDocumento").upper(),
                }
            )

    return rows


def collect_payments(
    folder: Path | str,
    start: date | None = None,
    end: date | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> PaymentsResult:
    """Lee todos los XML de la carpeta (y subcarpetas)."""

    files = sorted(
        path for path in Path(folder).rglob("*")
        if path.is_file() and path.suffix.lower() == ".xml"
    )
    result = PaymentsResult(xml_count=len(files))
    seen: set[str] = set()

    for number, path in enumerate(files, start=1):
        if progress:
            progress(number, len(files))

        try:
            rows = read_payment_rows(path.read_bytes(), path.name)
        except (OSError, ValueError) as error:
            result.errors.append((str(path), str(error)))
            continue

        if rows is None:
            continue

        # El mismo CFDI puede estar en dos carpetas: se cuenta una vez.
        uuid = rows[0]["UUID"] if rows else ""
        if uuid and uuid in seen:
            result.repeated += 1
            continue
        seen.add(uuid)

        issued = rows[0]["Fecha Emisión"] if rows else None
        if isinstance(issued, datetime) and (
            (start and issued.date() < start) or (end and issued.date() > end)
        ):
            result.skipped_by_date += 1
            continue

        result.payment_files += 1
        result.rows.extend(rows)

    result.rows.sort(key=lambda row: (str(row["Fecha Emisión"]), row["UUID"]))
    return result


def _format_sheet(sheet, columns, table_name: str) -> None:
    sheet.freeze_panes = "A2"

    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    sheet.row_dimensions[1].height = 30

    for number, name in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(number)].width = WIDTHS.get(name, 18)

    if sheet.max_row > 1:
        table = Table(
            displayName=table_name,
            ref=f"A1:{get_column_letter(len(columns))}{sheet.max_row}",
        )
        table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        sheet.add_table(table)


def _cell_value(value):
    if isinstance(value, Decimal):
        return float(value)
    return value


def write_excel(result: PaymentsResult, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    book = Workbook()
    sheet = book.active
    sheet.title = "Complementos de Pago"
    sheet.append(COLUMNS)

    for row in result.rows:
        sheet.append([_cell_value(row.get(name)) for name in COLUMNS])

    formats = {name: "#,##0.00" for name in MONEY_COLUMNS}
    formats.update({name: "dd/mm/yyyy hh:mm:ss" for name in DATETIME_COLUMNS})
    formats.update({name: "dd/mm/yyyy" for name in DATE_COLUMNS})
    formats["Tipo Cambio"] = "#,##0.0000"

    for name, number_format in formats.items():
        column = COLUMNS.index(name) + 1
        for line in range(2, sheet.max_row + 1):
            sheet.cell(row=line, column=column).number_format = number_format

    _format_sheet(sheet, COLUMNS, "ComplementosPago")

    errors = book.create_sheet("Errores")
    errors.append(("Archivo", "Error"))
    for path, message in result.errors:
        errors.append((path, message))
    errors.column_dimensions["A"].width = 80
    errors.column_dimensions["B"].width = 60
    _format_sheet(errors, ("Archivo", "Error"), "ErroresXML")
    errors.column_dimensions["A"].width = 80
    errors.column_dimensions["B"].width = 60

    book.save(output)
    book.close()
    return output

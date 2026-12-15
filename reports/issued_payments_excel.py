"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/issued_payments_excel.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Excel de complementos de pago EMITIDOS, con la estructura de
    C:\\CFDI_extractor\\extraer_complementos_pagos.py: un renglón por factura
    pagada y el desglose de IVA (16 %, 8 %, 0 %, exento) y retenciones.

    Igual que ese script:
    - Los impuestos salen de ImpuestosDR (Pagos 2.0), en la moneda del
      pago: importe del XML entre EquivalenciaDR. Pagos 1.0 no trae
      impuestos por factura y salen en cero.
    - Un pago sin facturas relacionadas da un renglón con importes en cero.

    Como en el reporte de recibidos: las fechas son fechas de Excel (fecha
    de pago dd/mm/aaaa), se ordena por fecha de emisión y un XML repetido
    (mismo UUID) se cuenta una vez.
===============================================================================
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable

from lxml import etree
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from reports.payments_excel import (
    _PARSER,
    PaymentsResult,
    _datetime,
    _day,
    _child,
    _descendants,
    _get,
    _local,
)
from reports.payments_excel import _format_sheet as _base_format

COLUMNS = (
    "Archivo XML",
    "UUID Complemento",
    "Fecha emisión complemento",
    "Serie complemento",
    "Folio complemento",
    "RFC Emisor",
    "Nombre Emisor",
    "RFC Receptor",
    "Nombre Receptor",
    "Número de pago",
    "Fecha Pago",
    "Monto del Pago",
    "Moneda Pago",
    "Tipo Cambio",
    "ID Documento",
    "Serie Factura",
    "Folio Factura",
    "Número Parcialidad",
    "Imp Saldo Ant",
    "Imp Pagado",
    "Imp Saldo Insoluto",
    "Moneda Documento",
    "Método de Pago Documento",
    "Objeto Impuesto",
    "Equivalencia DR",
    "Base IVA 16%",
    "IVA 16%",
    "Base IVA 8%",
    "IVA 8%",
    "Base IVA 0%",
    "Base IVA Exento",
    "IVA Retenido",
    "ISR Retenido",
)

TAX_COLUMNS = (
    "Base IVA 16%", "IVA 16%", "Base IVA 8%", "IVA 8%",
    "Base IVA 0%", "Base IVA Exento", "IVA Retenido", "ISR Retenido",
)

MONEY_COLUMNS = ("Monto del Pago", "Imp Saldo Ant", "Imp Pagado", "Imp Saldo Insoluto") + TAX_COLUMNS

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def _amount(value: str) -> Decimal:
    try:
        return Decimal(value) if value else ZERO
    except ArithmeticError:
        return ZERO


def document_taxes(document) -> dict[str, Decimal]:
    """IVA trasladado por tasa y retenciones de una factura pagada (Pagos 2.0)."""

    totals = {name: ZERO for name in TAX_COLUMNS}
    if document is None:
        return totals

    equivalence = _amount(_get(document, "EquivalenciaDR")) or Decimal(1)

    for transfer in _descendants(document, "TrasladoDR"):
        if _get(transfer, "ImpuestoDR") != "002":  # solo IVA
            continue
        base = _amount(_get(transfer, "BaseDR")) / equivalence
        amount = _amount(_get(transfer, "ImporteDR")) / equivalence
        rate = _amount(_get(transfer, "TasaOCuotaDR"))

        if _get(transfer, "TipoFactorDR") == "Exento":
            totals["Base IVA Exento"] += base
        elif rate == Decimal("0.16"):
            totals["Base IVA 16%"] += base
            totals["IVA 16%"] += amount
        elif rate == Decimal("0.08"):
            totals["Base IVA 8%"] += base
            totals["IVA 8%"] += amount
        elif rate == 0:
            totals["Base IVA 0%"] += base

    for withholding in _descendants(document, "RetencionDR"):
        amount = _amount(_get(withholding, "ImporteDR")) / equivalence
        tax = _get(withholding, "ImpuestoDR")
        if tax == "002":
            totals["IVA Retenido"] += amount
        elif tax == "001":
            totals["ISR Retenido"] += amount

    return {name: value.quantize(CENT) for name, value in totals.items()}


def read_issued_rows(content: bytes, file_name: str) -> list[dict] | None:
    """Renglones de un complemento de pago, o None si el XML no es tipo "P"."""

    root = etree.fromstring(content, _PARSER)
    if _local(root) != "Comprobante":
        raise ValueError("No es un CFDI")
    if _get(root, "TipoDeComprobante").upper() != "P":
        return None

    stamps = _descendants(root, "TimbreFiscalDigital")
    uuid = _get(stamps[0], "UUID") if stamps else ""
    issuer = _child(root, "Emisor")
    receiver = _child(root, "Receptor")

    common = {
        "Archivo XML": file_name,
        "UUID Complemento": uuid,
        "Fecha emisión complemento": _datetime(_get(root, "Fecha")),
        "Serie complemento": _get(root, "Serie"),
        "Folio complemento": _get(root, "Folio"),
        "RFC Emisor": _get(issuer, "Rfc"),
        "Nombre Emisor": _get(issuer, "Nombre"),
        "RFC Receptor": _get(receiver, "Rfc"),
        "Nombre Receptor": _get(receiver, "Nombre"),
    }

    rows = []
    for number, payment in enumerate(_descendants(root, "Pago"), start=1):
        exchange = _get(payment, "TipoCambioP")
        payment_values = {
            "Número de pago": number,
            "Fecha Pago": _day(_get(payment, "FechaPago")),
            "Monto del Pago": _amount(_get(payment, "Monto")),
            "Moneda Pago": _get(payment, "MonedaP"),
            "Tipo Cambio": _amount(exchange) if exchange else "",
        }

        documents = _descendants(payment, "DoctoRelacionado") or [None]
        for document in documents:
            row = dict(common)
            row.update(payment_values)
            row.update(
                {
                    "ID Documento": _get(document, "IdDocumento"),
                    "Serie Factura": _get(document, "Serie"),
                    "Folio Factura": _get(document, "Folio"),
                    "Número Parcialidad": _get(document, "NumParcialidad"),
                    "Imp Saldo Ant": _amount(_get(document, "ImpSaldoAnt")),
                    "Imp Pagado": _amount(_get(document, "ImpPagado")),
                    "Imp Saldo Insoluto": _amount(_get(document, "ImpSaldoInsoluto")),
                    "Moneda Documento": _get(document, "MonedaDR"),
                    "Método de Pago Documento": _get(document, "MetodoDePagoDR"),
                    "Objeto Impuesto": _get(document, "ObjetoImpDR"),
                    "Equivalencia DR": _get(document, "EquivalenciaDR"),
                }
            )
            row.update(document_taxes(document))
            rows.append(row)

    return rows


def collect_issued_payments(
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
            rows = read_issued_rows(path.read_bytes(), path.name)
        except (OSError, ValueError, etree.XMLSyntaxError) as error:
            result.errors.append((str(path), str(error)))
            continue

        if rows is None:
            continue

        uuid = (rows[0]["UUID Complemento"] if rows else "").upper()
        if uuid and uuid in seen:
            result.repeated += 1
            continue
        seen.add(uuid)

        issued = rows[0]["Fecha emisión complemento"] if rows else None
        if isinstance(issued, datetime) and (
            (start and issued.date() < start) or (end and issued.date() > end)
        ):
            result.skipped_by_date += 1
            continue

        result.payment_files += 1
        result.rows.extend(rows)

    result.rows.sort(
        key=lambda row: (str(row["Fecha emisión complemento"]), row["UUID Complemento"], row["Número de pago"])
    )
    return result


def _width(name: str) -> int:
    return min(max(len(name) + 3, 16), 35)


def write_excel(result: PaymentsResult, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    book = Workbook()
    sheet = book.active
    sheet.title = "Complementos de Pago"
    sheet.sheet_view.showGridLines = False
    sheet.append(COLUMNS)

    for row in result.rows:
        sheet.append(
            [float(v) if isinstance(v, Decimal) else v for v in (row.get(name, "") for name in COLUMNS)]
        )

    formats = {name: "#,##0.00" for name in MONEY_COLUMNS}
    formats["Fecha emisión complemento"] = "dd/mm/yyyy hh:mm:ss"
    formats["Fecha Pago"] = "dd/mm/yyyy"
    formats["Tipo Cambio"] = "#,##0.0000"
    for name, number_format in formats.items():
        column = COLUMNS.index(name) + 1
        for line in range(2, sheet.max_row + 1):
            sheet.cell(row=line, column=column).number_format = number_format

    _base_format(sheet, COLUMNS, "TablaComplementosPago")
    sheet.row_dimensions[1].height = 32

    for number, name in enumerate(COLUMNS, start=1):
        sheet.column_dimensions[get_column_letter(number)].width = _width(name)

    errors = book.create_sheet("Errores")
    errors.sheet_view.showGridLines = False
    errors.append(("Archivo XML", "Error"))
    for path, message in result.errors:
        errors.append((path, message))
    _base_format(errors, ("Archivo XML", "Error"), "TablaErrores")
    errors.column_dimensions["A"].width = 80
    errors.column_dimensions["B"].width = 60

    book.save(output)
    book.close()
    return output

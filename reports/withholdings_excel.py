"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/withholdings_excel.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Reporte de retenciones (IVA, ISR, IEPS) de los CFDI de una empresa,
    separado en Recibidos (retenciones que hizo, a enterar) y Emitidos
    (retenciones que le hicieron, acreditables).

    Criterios (decididos por el usuario, 15/12/2026):
    - Mes de la retención: PUE en el mes de emisión de la factura; PPD en
      el mes en que se pagó, con la retención que trae el complemento de
      pago (Pagos 2.0, RetencionDR).
    - Importes del resumen en pesos: PUE con el TipoCambio de la factura;
      PPD con el TipoCambioP del pago (ImporteDR / EquivalenciaDR).

    Si el pago no desglosa impuestos por factura (Pagos 1.0), la retención
    se calcula en proporción a lo pagado y se marca "Proporcional".
    El XML no dice si un CFDI fue cancelado; eso se revisa con Metadata.
===============================================================================
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable

from lxml import etree
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from reports.payments_excel import (
    _PARSER,
    _child,
    _decimal,
    _descendants,
    _format_sheet,
    _get,
    _local,
)

TAXES = {"001": "ISR", "002": "IVA", "003": "IEPS"}
SUMMARY_TAXES = ("IVA", "ISR", "IEPS")
"""Orden de las columnas del resumen (debe coincidir con SUMMARY_COLUMNS)."""
ZERO = Decimal("0")
CENT = Decimal("0.01")

RECEIVED = "Recibidos"
ISSUED = "Emitidos"

SIDE_TITLE = {
    RECEIVED: "Retenciones que hice (a enterar)",
    ISSUED: "Retenciones que me hicieron (acreditables)",
}


@dataclass(slots=True)
class InvoiceRow:
    side: str
    file: str
    uuid: str
    issued_at: datetime
    kind: str
    series: str
    folio: str
    counterpart_rfc: str
    counterpart_name: str
    method: str
    form: str
    currency: str
    exchange: Decimal
    subtotal: Decimal
    transferred_vat: Decimal
    withheld: dict[str, Decimal]
    total: Decimal
    paid_withheld_mxn: dict[str, Decimal] = field(default_factory=dict)
    payments: int = 0

    def withheld_mxn(self, tax: str) -> Decimal:
        return self.withheld.get(tax, ZERO) * self.exchange

    @property
    def ppd_status(self) -> str:
        if self.method != "PPD":
            return ""
        if not self.payments:
            return "Sin complemento de pago"
        pending = any(
            (self.withheld_mxn(tax) - self.paid_withheld_mxn.get(tax, ZERO)).quantize(CENT) > ZERO
            for tax in TAXES.values()
        )
        return "Pagada en parte" if pending else "Pagada"


@dataclass(slots=True)
class PaymentRow:
    side: str
    file: str
    uuid: str
    paid_at: date
    counterpart_rfc: str
    counterpart_name: str
    invoice_uuid: str
    invoice_series: str
    invoice_folio: str
    installment: str
    currency: str
    exchange: Decimal
    paid: Decimal
    withheld: dict[str, Decimal]
    """En la moneda del pago."""
    source: str
    """"Complemento" o "Proporcional (sin desglose)"."""

    def withheld_mxn(self, tax: str) -> Decimal:
        return self.withheld.get(tax, ZERO) * self.exchange


@dataclass(slots=True)
class WithholdingsResult:
    rfc: str
    invoices: list[InvoiceRow] = field(default_factory=list)
    payments: list[PaymentRow] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    xml_count: int = 0

    def monthly(self) -> dict[str, dict[str, dict[str, Decimal]]]:
        """
        lado -> "AAAA-MM" -> columna -> importe en pesos.

        Columnas: "<impuesto> PUE", "<impuesto> PPD" por cada impuesto.
        """

        summary: dict = {RECEIVED: defaultdict(lambda: defaultdict(Decimal)),
                         ISSUED: defaultdict(lambda: defaultdict(Decimal))}

        for row in self.invoices:
            if row.method == "PPD":
                continue
            month = f"{row.issued_at:%Y-%m}"
            sign = Decimal(-1) if row.kind == "E" else Decimal(1)
            for tax in TAXES.values():
                summary[row.side][month][f"{tax} PUE"] += sign * row.withheld_mxn(tax)

        for row in self.payments:
            month = f"{row.paid_at:%Y-%m}"
            for tax in TAXES.values():
                summary[row.side][month][f"{tax} PPD"] += row.withheld_mxn(tax)

        return summary


def _rate(value: str) -> Decimal:
    return _decimal(value) or Decimal("1")


def _date(value: str) -> date | None:
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def _withheld(node) -> dict[str, Decimal]:
    """Suma de Retencion (Impuesto, Importe) bajo un nodo Retenciones."""

    totals: dict[str, Decimal] = defaultdict(Decimal)
    if node is None:
        return totals
    for item in node:
        tax = TAXES.get(_get(item, "Impuesto"))
        if tax and _local(item) == "Retencion":
            totals[tax] += _decimal(_get(item, "Importe")) or ZERO
    return totals


def _side(rfc: str, issuer: str, receiver: str) -> str | None:
    if receiver == rfc:
        return RECEIVED
    if issuer == rfc:
        return ISSUED
    return None


def _read(content: bytes):
    try:
        root = etree.fromstring(content, _PARSER)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"XML inválido: {error}") from error
    if _local(root) != "Comprobante":
        raise ValueError("El XML no es un comprobante (CFDI).")
    return root


def _common(root, rfc: str):
    issuer = _child(root, "Emisor")
    receiver = _child(root, "Receptor")
    issuer_rfc = _get(issuer, "Rfc").upper()
    receiver_rfc = _get(receiver, "Rfc").upper()
    side = _side(rfc, issuer_rfc, receiver_rfc)
    counterpart = issuer if side == RECEIVED else receiver
    stamps = _descendants(root, "TimbreFiscalDigital")
    uuid = _get(stamps[0], "UUID").upper() if stamps else ""
    return side, counterpart, uuid


def read_invoice(content: bytes, file_name: str, rfc: str) -> InvoiceRow | None:
    """Factura (I o E) con retenciones; None si no aplica."""

    root = _read(content)
    kind = _get(root, "TipoDeComprobante").upper()
    if kind not in ("I", "E"):
        return None

    taxes = _child(root, "Impuestos")
    withheld = _withheld(_child(taxes, "Retenciones"))
    if not any(withheld.values()):
        return None

    side, counterpart, uuid = _common(root, rfc)
    if side is None:
        return None

    transferred = ZERO
    for item in _child(taxes, "Traslados") if _child(taxes, "Traslados") is not None else ():
        if _get(item, "Impuesto") == "002":
            transferred += _decimal(_get(item, "Importe")) or ZERO

    currency = _get(root, "Moneda") or "MXN"

    return InvoiceRow(
        side=side,
        file=file_name,
        uuid=uuid,
        issued_at=datetime.fromisoformat(_get(root, "Fecha")),
        kind=kind,
        series=_get(root, "Serie"),
        folio=_get(root, "Folio"),
        counterpart_rfc=_get(counterpart, "Rfc").upper(),
        counterpart_name=_get(counterpart, "Nombre"),
        method=_get(root, "MetodoPago").upper(),
        form=_get(root, "FormaPago"),
        currency=currency,
        exchange=Decimal("1") if currency == "MXN" else _rate(_get(root, "TipoCambio")),
        subtotal=_decimal(_get(root, "SubTotal")) or ZERO,
        transferred_vat=transferred,
        withheld=dict(withheld),
        total=_decimal(_get(root, "Total")) or ZERO,
    )


def read_payments(
    content: bytes,
    file_name: str,
    rfc: str,
    invoices: dict[str, InvoiceRow],
) -> list[PaymentRow] | None:
    """
    Retenciones de un complemento de pago, por factura pagada.

    invoices: facturas con retención por UUID, para Pagos 1.0.
    """

    root = _read(content)
    if _get(root, "TipoDeComprobante").upper() != "P":
        return None

    side, counterpart, uuid = _common(root, rfc)
    if side is None:
        return None

    rows: list[PaymentRow] = []

    for payment in _descendants(root, "Pago"):
        paid_at = _date(_get(payment, "FechaPago"))
        if paid_at is None:
            continue
        currency = _get(payment, "MonedaP") or "MXN"
        exchange = Decimal("1") if currency == "MXN" else _rate(_get(payment, "TipoCambioP"))

        for document in (d for d in payment if _local(d) == "DoctoRelacionado"):
            invoice_uuid = _get(document, "IdDocumento").upper()
            paid = _decimal(_get(document, "ImpPagado")) or ZERO
            equivalence = _rate(_get(document, "EquivalenciaDR"))

            withheld: dict[str, Decimal] = defaultdict(Decimal)
            for item in _descendants(document, "RetencionDR"):
                tax = TAXES.get(_get(item, "ImpuestoDR"))
                if tax:
                    withheld[tax] += (_decimal(_get(item, "ImporteDR")) or ZERO) / equivalence

            source = "Complemento"
            invoice = invoices.get(invoice_uuid)

            has_tax_detail = any(
                _local(child) == "ImpuestosDR" for child in document
            )

            if not has_tax_detail and invoice is not None and invoice.total:
                # Sin desglose (Pagos 1.0 u ObjetoImpDR sin impuestos):
                # se prorratea la retención de la factura con lo pagado.
                share = paid * equivalence / invoice.total
                for tax, amount in invoice.withheld.items():
                    withheld[tax] = amount * share / equivalence
                source = "Proporcional (sin desglose)"

            if not any(withheld.values()):
                continue

            rows.append(
                PaymentRow(
                    side=side,
                    file=file_name,
                    uuid=uuid,
                    paid_at=paid_at,
                    counterpart_rfc=_get(counterpart, "Rfc").upper(),
                    counterpart_name=_get(counterpart, "Nombre"),
                    invoice_uuid=invoice_uuid,
                    invoice_series=_get(document, "Serie"),
                    invoice_folio=_get(document, "Folio"),
                    installment=_get(document, "NumParcialidad"),
                    currency=currency,
                    exchange=exchange,
                    paid=paid,
                    withheld=dict(withheld),
                    source=source,
                )
            )

    return rows


def collect_withholdings(
    folder: Path | str,
    rfc: str,
    start: date | None = None,
    end: date | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> WithholdingsResult:
    """
    Lee todos los XML de la carpeta. El periodo filtra por la fecha en que
    cuenta la retención: emisión (facturas) o pago (complementos).
    """

    rfc = rfc.strip().upper()
    files = sorted(
        path for path in Path(folder).rglob("*")
        if path.is_file() and path.suffix.lower() == ".xml"
    )
    result = WithholdingsResult(rfc=rfc, xml_count=len(files))

    contents: list[tuple[Path, bytes]] = []
    invoices: dict[str, InvoiceRow] = {}

    # Primera vuelta: facturas (las necesitan los pagos de Pagos 1.0).
    for number, path in enumerate(files, start=1):
        if progress:
            progress(number, len(files) * 2)
        try:
            content = path.read_bytes()
            row = read_invoice(content, path.name, rfc)
        except (OSError, ValueError) as error:
            result.errors.append((str(path), str(error)))
            continue
        contents.append((path, content))
        if row is not None and row.uuid not in invoices:
            invoices[row.uuid] = row

    # Segunda vuelta: complementos de pago.
    seen_payments: set[tuple[str, str]] = set()
    for number, (path, content) in enumerate(contents, start=len(files) + 1):
        if progress:
            progress(number, len(files) * 2)
        try:
            rows = read_payments(content, path.name, rfc, invoices)
        except ValueError as error:
            result.errors.append((str(path), str(error)))
            continue
        for row in rows or ():
            key = (row.uuid, row.invoice_uuid)
            if key in seen_payments:
                continue
            seen_payments.add(key)
            result.payments.append(row)

    # Lo pagado de cada PPD, para su estado.
    for payment in result.payments:
        invoice = invoices.get(payment.invoice_uuid)
        if invoice is None:
            continue
        invoice.payments += 1
        for tax in TAXES.values():
            invoice.paid_withheld_mxn[tax] = (
                invoice.paid_withheld_mxn.get(tax, ZERO) + payment.withheld_mxn(tax)
            )

    def inside(day: date) -> bool:
        return (start is None or day >= start) and (end is None or day <= end)

    result.invoices = sorted(
        (row for row in invoices.values() if inside(row.issued_at.date())),
        key=lambda row: (row.issued_at, row.uuid),
    )
    result.payments = sorted(
        (row for row in result.payments if inside(row.paid_at)),
        key=lambda row: (row.paid_at, row.uuid, row.invoice_uuid),
    )
    return result


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------

INVOICE_COLUMNS = (
    "XML", "UUID", "Fecha Emisión", "Tipo", "Serie", "Folio", "RFC", "Nombre",
    "Método de Pago", "Forma de Pago", "Moneda", "Tipo Cambio", "SubTotal",
    "IVA Trasladado", "IVA Retenido", "ISR Retenido", "IEPS Retenido", "Total",
    "IVA Retenido MXN", "ISR Retenido MXN", "IEPS Retenido MXN",
    "Mes de la Retención", "Estado PPD",
    "IVA Ret. Pagado MXN", "ISR Ret. Pagado MXN",
)

PAYMENT_COLUMNS = (
    "XML", "UUID Pago", "Fecha Pago", "RFC", "Nombre", "UUID Factura",
    "Serie Factura", "Folio Factura", "Parcialidad", "Moneda Pago",
    "Tipo Cambio", "ImpPagado", "IVA Retenido", "ISR Retenido",
    "IEPS Retenido", "IVA Retenido MXN", "ISR Retenido MXN",
    "IEPS Retenido MXN", "Origen",
)

SUMMARY_COLUMNS = ("Mes",) + tuple(
    f"{tax} {part}" for tax in SUMMARY_TAXES for part in ("PUE", "PPD", "Total")
)

_MONEY = "#,##0.00"
_DATE = "dd/mm/yyyy"


def _money(value: Decimal) -> float:
    return float(value.quantize(CENT))


def _invoice_values(row: InvoiceRow) -> list:
    month = (
        "Según pago" if row.method == "PPD" else f"{row.issued_at:%Y-%m}"
    )
    return [
        row.file, row.uuid, row.issued_at.date(), row.kind, row.series, row.folio,
        row.counterpart_rfc, row.counterpart_name, row.method, row.form,
        row.currency, float(row.exchange), _money(row.subtotal),
        _money(row.transferred_vat),
        _money(row.withheld.get("IVA", ZERO)), _money(row.withheld.get("ISR", ZERO)),
        _money(row.withheld.get("IEPS", ZERO)), _money(row.total),
        _money(row.withheld_mxn("IVA")), _money(row.withheld_mxn("ISR")),
        _money(row.withheld_mxn("IEPS")), month, row.ppd_status,
        _money(row.paid_withheld_mxn.get("IVA", ZERO)) if row.method == "PPD" else None,
        _money(row.paid_withheld_mxn.get("ISR", ZERO)) if row.method == "PPD" else None,
    ]


def _payment_values(row: PaymentRow) -> list:
    return [
        row.file, row.uuid, row.paid_at, row.counterpart_rfc, row.counterpart_name,
        row.invoice_uuid, row.invoice_series, row.invoice_folio, row.installment,
        row.currency, float(row.exchange), _money(row.paid),
        _money(row.withheld.get("IVA", ZERO)), _money(row.withheld.get("ISR", ZERO)),
        _money(row.withheld.get("IEPS", ZERO)), _money(row.withheld_mxn("IVA")),
        _money(row.withheld_mxn("ISR")), _money(row.withheld_mxn("IEPS")), row.source,
    ]


def _sheet(book, title, columns, rows, table, formats):
    sheet = book.create_sheet(title)
    sheet.append(columns)
    for values in rows:
        sheet.append(values)
    for name, number_format in formats.items():
        if name not in columns:
            continue
        column = columns.index(name) + 1
        for line in range(2, sheet.max_row + 1):
            sheet.cell(row=line, column=column).number_format = number_format
    _format_sheet(sheet, columns, table)
    for number, name in enumerate(columns, start=1):
        width = 38 if "UUID" in name else 34 if name == "Nombre" else 15
        sheet.column_dimensions[get_column_letter(number)].width = width
    return sheet


def write_excel(result: WithholdingsResult, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    book = Workbook()
    summary = book.active
    summary.title = "Resumen"

    money_columns = {name: _MONEY for name in INVOICE_COLUMNS + PAYMENT_COLUMNS
                     if any(word in name for word in ("Retenido", "Pagado", "Total", "SubTotal", "Trasladado", "ImpPagado"))}
    money_columns.update({"Fecha Emisión": _DATE, "Fecha Pago": _DATE,
                          "Tipo Cambio": "#,##0.0000"})

    monthly = result.monthly()
    line = 1
    summary.cell(line, 1, f"Retenciones de {result.rfc} (importes en pesos)").font = Font(bold=True, size=13)
    line += 1
    summary.cell(
        line, 1,
        "PUE: mes de emisión de la factura. PPD: mes de pago según el complemento.",
    )
    line += 2

    for side in (RECEIVED, ISSUED):
        summary.cell(line, 1, f"{side}: {SIDE_TITLE[side]}").font = Font(bold=True, size=12)
        line += 1
        for column, name in enumerate(SUMMARY_COLUMNS, start=1):
            cell = summary.cell(line, column, name)
            cell.font = Font(bold=True)
        line += 1

        months = monthly[side]
        totals = defaultdict(Decimal)
        for month in sorted(months):
            values = months[month]
            row = [month]
            for tax in SUMMARY_TAXES:
                pue, ppd = values[f"{tax} PUE"], values[f"{tax} PPD"]
                row += [_money(pue), _money(ppd), _money(pue + ppd)]
                totals[f"{tax} PUE"] += pue
                totals[f"{tax} PPD"] += ppd
            for column, value in enumerate(row, start=1):
                cell = summary.cell(line, column, value)
                if column > 1:
                    cell.number_format = _MONEY
            line += 1

        total_row = ["Total"]
        for tax in SUMMARY_TAXES:
            pue, ppd = totals[f"{tax} PUE"], totals[f"{tax} PPD"]
            total_row += [_money(pue), _money(ppd), _money(pue + ppd)]
        for column, value in enumerate(total_row, start=1):
            cell = summary.cell(line, column, value)
            cell.font = Font(bold=True)
            if column > 1:
                cell.number_format = _MONEY
        line += 3

    summary.column_dimensions["A"].width = 12
    for column in range(2, len(SUMMARY_COLUMNS) + 1):
        summary.column_dimensions[get_column_letter(column)].width = 14

    for side, short in ((RECEIVED, "Rec"), (ISSUED, "Emi")):
        _sheet(
            book, f"Facturas {side}", INVOICE_COLUMNS,
            [_invoice_values(r) for r in result.invoices if r.side == side],
            f"Facturas{short}", money_columns,
        )
        _sheet(
            book, f"Pagos PPD {side}", PAYMENT_COLUMNS,
            [_payment_values(r) for r in result.payments if r.side == side],
            f"Pagos{short}", money_columns,
        )

    errors = _sheet(book, "Errores", ("Archivo", "Error"), result.errors, "ErroresRet", {})
    errors.column_dimensions["A"].width = 80
    errors.column_dimensions["B"].width = 60

    book.save(output)
    book.close()
    return output

"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/resico.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Facturas de personas físicas del Régimen Simplificado de Confianza (626):
    que traigan la retención de ISR del 1.25% sobre el importe sin IVA
    (artículo 113-J de la LISR). Señala las que no la traen, las que retienen
    otro importe y las que el mismo proveedor emitió con otro régimen.

    El sector primario exento no lleva retención, pero solo si la factura
    trae en su descripción la leyenda del artículo 113-E, noveno párrafo.
===============================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from openpyxl import Workbook

from reports import diot
from reports.diot import MONEY, ZERO, Cfdi, PaidRow
from reports.missing_xml import metadata_folder, saved_metadata
from reports.tax_sources import plain
from reports.taxes import TOLERANCE

REGIME, RATE = "626", Decimal("0.0125")
MISSING, OTHER_RATE, OTHER_REGIME = "Sin retención", "Retención distinta", "Otro régimen"
EXEMPT, RIGHT = "Exenta con leyenda", "Correcta"
STATES = (MISSING, OTHER_RATE, OTHER_REGIME, EXEMPT, RIGHT)
LEGEND = re.compile(r"113\s*-?\s*e\b")


@dataclass(slots=True)
class Row:
    cfdi: Cfdi
    base: Decimal
    """Importe de la factura sin IVA y antes de retenciones."""
    state: str
    paid: list[date]
    detail: str

    @property
    def withheld(self) -> Decimal:
        return self.cfdi.amounts["ret_isr"]

    @property
    def expected(self) -> Decimal:
        return ZERO if self.state == EXEMPT else (self.base * RATE).quantize(Decimal("0.01"), ROUND_HALF_UP)

    @property
    def missing(self) -> Decimal:
        """Lo que faltó retener; negativo si se retuvo de más."""

        return self.expected - self.withheld

    @property
    def wrong(self) -> bool:
        return self.state in (MISSING, OTHER_RATE, OTHER_REGIME)


@dataclass(slots=True)
class Result:
    rfc: str
    rows: list[Row]
    xml_count: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def wrong(self) -> list[Row]:
        return [row for row in self.rows if row.wrong]


def _has_legend(cfdi: Cfdi) -> bool:
    root = diot.read_root(cfdi.path)
    return root is not None and any(
        diot._local(node) == "Concepto" and LEGEND.search(plain(node.get("Descripcion", ""))) for node in root.iter())


def _classify(cfdi: Cfdi, base: Decimal) -> tuple[str, str]:
    withheld, expected = cfdi.amounts["ret_isr"], base * RATE
    if cfdi.regime != REGIME:
        return OTHER_REGIME, (f"La factura dice régimen {cfdi.regime or 'vacío'} y otras del mismo proveedor en el año dicen {REGIME}: "
                              "confirme su régimen con la constancia de situación fiscal.")
    if abs(withheld - expected) <= TOLERANCE and (withheld or not base):
        return RIGHT, ""
    if not withheld:
        if _has_legend(cfdi):
            return EXEMPT, "Trae la leyenda de exención del artículo 113-E, noveno párrafo."
        return MISSING, f"No trae retención de ISR; debía ser {expected:,.2f}."
    return OTHER_RATE, f"Retuvo {withheld:,.2f} ({withheld / base:.2%} de la base); debía ser {expected:,.2f}." if base else "Retención sin base."


def review(cfdis: dict[str, Cfdi], statuses: dict[str, str] | None = None, control: dict[str, PaidRow] | None = None) -> list[Row]:
    """Las facturas vigentes de proveedores personas físicas RESICO, de cualquier fecha."""

    statuses, control = statuses or {}, control or {}
    live = [item for item in cfdis.values() if str(statuses.get(item.uuid, "1")).strip() != "0"]
    invoices = [item for item in live if item.kind == "I" and item.issued and len(item.issuer) == 13]
    years = {(item.issuer, item.issued.year) for item in invoices if item.regime == REGIME}
    paid: dict[str, set[date]] = {}
    for item in live:
        for payment in item.payments:
            paid.setdefault(payment.document, set()).add(payment.paid)
    rows = []
    for item in invoices:
        if (item.issuer, item.issued.year) not in years:
            continue
        amounts = item.amounts
        base = item.total + amounts["ret_isr"] + amounts["ret_iva"] - amounts["i16"] - amounts["i8"]
        days = paid.get(item.uuid, set())
        if not days and item.uuid in control and control[item.uuid].paid:
            days = {control[item.uuid].paid}
        state, detail = _classify(item, base)
        rows.append(Row(item, base, state, sorted(days), detail))
    return sorted(rows, key=lambda row: (STATES.index(row.state), row.cfdi.issued, row.cfdi.issuer_name, row.cfdi.folio))


def of_month(sheet: diot.Worksheet) -> list[Row]:
    """Las que están en la DIOT del mes, salvo las que se decidió que no entran."""

    mine = {entry.invoice: entry for entry in sheet.entries if entry.enters is not False and entry.kind != diot.CREDIT}
    # Solo se revisan los proveedores del mes, pero con todas sus facturas: así se ve si cambian de régimen.
    issuers = {sheet.received[uuid].issuer for uuid in mine if uuid in sheet.received}
    rows = [row for row in review({uuid: item for uuid, item in sheet.received.items() if item.issuer in issuers}) if row.cfdi.uuid in mine]
    for row in rows:
        if not row.paid and mine[row.cfdi.uuid].paid:
            row.paid = [mine[row.cfdi.uuid].paid]
    return rows


def check(base: Path | str, rfc: str, start: date, end: date, payments_file: Path | str | None = None) -> Result:
    """Las emitidas o pagadas en el periodo."""

    base, rfc = Path(base), rfc.upper()
    cfdis, count = diot.collect(base / "Recibidos" / rfc, rfc)
    _, metadata = saved_metadata(metadata_folder(base, "Recibidos", rfc))
    statuses = {uuid: str(row.get("Estatus", "")).strip() for uuid, row in metadata.items()}
    control = diot.read_payment_control(Path(payments_file)) if payments_file else None
    result = Result(rfc, [
        row for row in review(cfdis, statuses, control) if any(start <= day <= end for day in (row.cfdi.issued, *row.paid))
    ], count)
    if control is None:
        result.notes.append("Sin Excel de Bancos: no se puede decir cuándo se pagaron las facturas PUE.")
    unknown = sum(1 for row in result.rows if row.cfdi.uuid not in statuses)
    if unknown:
        result.notes.append(f"{unknown} factura(s) no están en la metadata: se tomaron como vigentes.")
    return result


def summary(rows: list[Row]) -> list[str]:
    """Una frase por cada situación que hay que revisar."""

    texts = {
        MISSING: "sin la retención de ISR del 1.25%: faltó retener {0:,.2f}.",
        OTHER_RATE: "con una retención de ISR distinta al 1.25%: diferencia neta de {0:,.2f}.",
        OTHER_REGIME: "con un régimen distinto al 626 que usa el mismo proveedor en el año.",
    }
    found = []
    for state, text in texts.items():
        mine = [row for row in rows if row.state == state]
        if mine:
            found.append(f"{len(mine)} factura(s) de personas físicas RESICO " + text.format(sum((row.missing for row in mine), ZERO)))
    return found


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------

COLUMNS = ("Situación", "Proveedor", "RFC", "Fecha", "Folio", "Folio fiscal", "Método", "Fecha de pago", "Base sin IVA",
           "ISR retenido", "ISR al 1.25%", "Faltó retener", "Tasa", "Detalle")
WIDTHS = (20, 40, 16, 12, 14, 39, 9, 22, 16, 14, 14, 14, 9, 90)


def values(row: Row) -> list:
    cfdi = row.cfdi
    return [row.state, cfdi.issuer_name, cfdi.issuer, cfdi.issued, cfdi.folio, cfdi.uuid, cfdi.method,
            ", ".join(f"{day:%d/%m/%Y}" for day in row.paid), row.base, row.withheld, row.expected, row.missing,
            row.withheld / row.base if row.base else None, row.detail]


def write_rows(page, rows: list[Row]) -> None:
    diot._header(page, list(COLUMNS), dict(enumerate(WIDTHS, start=1)))
    for row in rows:
        page.append(values(row))
        cells = page[page.max_row]
        cells[3].number_format = "dd/mm/yyyy"
        for cell in cells[8:12]:
            cell.number_format = MONEY
        cells[12].number_format = "0.00%"
    page.auto_filter.ref = page.dimensions


def write_excel(result: Result, start: date, end: date, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    page = book.active
    page.title = "Resumen"
    diot._header(page, ["Proveedor", "RFC", "Facturas", "Base sin IVA", "ISR retenido", "ISR al 1.25%", "Faltó retener", MISSING, OTHER_RATE, OTHER_REGIME],
                 {1: 44, 2: 16, 3: 10, 4: 18, 5: 16, 6: 16, 7: 16, 8: 14, 9: 14, 10: 14})
    groups: dict[str, list[Row]] = {}
    for row in result.rows:
        groups.setdefault(row.cfdi.issuer, []).append(row)
    order = sorted(groups.items(), key=lambda pair: (-sum(1 for row in pair[1] if row.wrong), pair[1][0].cfdi.issuer_name))
    for rfc, rows in order:
        page.append([rows[0].cfdi.issuer_name, rfc, len(rows), *(sum((getattr(row, name) for row in rows), ZERO)
                                                                for name in ("base", "withheld", "expected", "missing")),
                     *(sum(1 for row in rows if row.state == state) or None for state in (MISSING, OTHER_RATE, OTHER_REGIME))])
        for cell in page[page.max_row][3:7]:
            cell.number_format = MONEY
    page.auto_filter.ref = page.dimensions
    for text in ("", f"Facturas emitidas o pagadas del {start:%d/%m/%Y} al {end:%d/%m/%Y}, vigentes, de personas físicas con régimen 626.",
                 "Las diferencias de hasta $1 se toman como correctas.", *summary(result.rows), *result.notes):
        page.append([text])
    write_rows(book.create_sheet("Por revisar"), result.wrong)
    write_rows(book.create_sheet("Todas"), result.rows)
    book.save(output)
    book.close()
    return output

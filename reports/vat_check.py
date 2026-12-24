"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/vat_check.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    «Validar IVA» de un mes: lo declarado (o lo que se va a declarar) contra
    los auxiliares de contabilidad y contra los XML y lo validado en la DIOT.

    Cada renglón dice si cuadra, y cada diferencia lista las facturas o
    pólizas que la forman. Los criterios de qué entra en el mes son los de
    reports/taxes.py; aquí solo se comparan.
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook

from reports import diot, resico, tax_sources, taxes
from reports.diot import MONEY, ZERO, Cfdi, month_label
from reports.tax_return import TaxReturn
from reports.taxes import BOLD, FEES, INVOICE, PAYMENT, RENT, RESICO, TOLERANCE, Item, Mismatch, Taxes, pesos

ONLY_XML = "Solo en los XML"
BACK = 6
"""Meses anteriores de emitidos que se leen para saber de cuándo es una factura cobrada."""

CHARGED, CREDIT, NET = "iva_cobrado", "iva_acreditable", "iva_neto"
VAT_KEPT, ISR_TEN, ISR_RESICO = "iva_retenido", "isr_10", "isr_resico"
ROWS = {
    CHARGED: "IVA trasladado (cobrado)",
    CREDIT: "IVA acreditable (pagado)",
    NET: "IVA a cargo (a favor, en negativo)",
    VAT_KEPT: "IVA retenido a proveedores",
    ISR_TEN: "ISR retenido 10% (honorarios y arrendamiento)",
    ISR_RESICO: "ISR retenido 1.25% (RESICO)",
}
TYPED = (CHARGED, CREDIT, VAT_KEPT, ISR_TEN, ISR_RESICO)
"""Los importes que se capturan antes de presentar; el neto se calcula."""
BOOKS = {
    CHARGED: tax_sources.VAT_CHARGED, CREDIT: tax_sources.VAT_CREDIT, VAT_KEPT: tax_sources.VAT_WITHHELD,
    ISR_TEN: tax_sources.ISR_FEES, ISR_RESICO: tax_sources.ISR_RESICO,
}
SHEETS = {
    CHARGED: "Trasladado que difiere", CREDIT: "Acreditable que difiere", VAT_KEPT: "IVA retenido que difiere",
    ISR_TEN: "ISR 10% que difiere", ISR_RESICO: "ISR 1.25% que difiere",
}
MATCHES, TOGETHER, REVIEW, PENDING, NO_AMOUNT = "Cuadra", "Cuadra en suma", "Revisar", "Falta validar", "Sin importe"


@dataclass(slots=True)
class Row:
    key: str
    concept: str
    declared: Decimal | None
    ledger: Decimal | None
    app: Decimal
    """XML vigentes en el trasladado; lo validado en la DIOT en lo demás."""
    state: str = ""

    @property
    def against_ledger(self) -> Decimal | None:
        return None if self.declared is None or self.ledger is None else self.declared - pesos(self.ledger)

    @property
    def against_app(self) -> Decimal | None:
        return None if self.declared is None else self.declared - pesos(self.app)


@dataclass(slots=True)
class Check:
    rfc: str
    month: str
    presented: TaxReturn | None
    """La declaración cargada, o None si se valida antes de presentar."""
    rows: list[Row] = field(default_factory=list)
    differences: dict[str, list[Mismatch]] = field(default_factory=dict)
    """Contabilidad contra XML o DIOT, por renglón."""
    notes: list[str] = field(default_factory=list)
    """Qué explica las diferencias."""
    pending: list[str] = field(default_factory=list)
    """Lo que falta revisar."""
    resico: list[resico.Row] = field(default_factory=list)
    """Facturas del mes de personas físicas RESICO sin la retención correcta."""

    @property
    def ready(self) -> bool:
        return not self.pending and all(row.state in (MATCHES, TOGETHER) for row in self.rows)


# ----------------------------------------------------------------------
# Lo declarado
# ----------------------------------------------------------------------


def declared_amounts(presented: TaxReturn) -> dict[str, Decimal]:
    """Los importes de la declaración presentada; falta el que no se declaró."""

    found = {key: value for key in (CHARGED, CREDIT, VAT_KEPT) if (value := presented.get(key)) is not None}
    ten = [value for key in ("isr_honorarios", "isr_arrendamiento") if (value := presented.get(key)) is not None]
    if ten:
        found[ISR_TEN] = sum(ten, ZERO)
    if (resico := presented.get("isr_resico")) is not None:
        found[ISR_RESICO] = resico
    return found


def _draft_file(folder: Path, month: str) -> Path:
    return folder / month / "por presentar.json"


def save_draft(folder: Path, month: str, amounts: dict[str, Decimal]) -> None:
    """Guarda lo capturado antes de presentar, para no volver a escribirlo."""

    diot._write_json(_draft_file(folder, month), {key: str(value) for key, value in amounts.items()})


def load_draft(folder: Path, month: str) -> dict[str, Decimal]:
    return {key: value for key, text in diot._read_json(_draft_file(folder, month)).items()
            if key in TYPED and (value := tax_sources.amount(text)) is not None}


# ----------------------------------------------------------------------
# Partidas que difieren
# ----------------------------------------------------------------------


def _is_cancelled(source: Taxes, uuid: str) -> bool:
    return str(source.metadata.get(uuid, {}).get("Estatus", "1")).strip() == "0"


def _charged_differences(source: Taxes) -> list[Mismatch]:
    items: dict[str, Item] = {}
    for one in source.collected:
        if one.kind not in (INVOICE, PAYMENT):
            continue
        vat = one.amounts["i16"] + one.amounts["i8"]
        if one.invoice in items:  # otra parcialidad de la misma factura
            items[one.invoice].amount += vat
            continue
        invoice = source.issued.get(one.invoice)
        items[one.invoice] = Item(one.folio or (invoice.folio if invoice else ""), one.invoice, one.cfdi.issuer_name, vat, one)
    payments: dict[str, list[tuple[Cfdi, date]]] = {}
    for cfdi in source.issued.values():
        if cfdi.kind == "P" and not _is_cancelled(source, cfdi.uuid):
            for payment in cfdi.payments:
                payments.setdefault(payment.document, []).append((cfdi, payment.paid))

    def why_books(cfdi: Cfdi | None, posted: Decimal) -> str:
        if cfdi is None:
            return "No se encontró en los XML una factura con ese cliente y folio."
        if _is_cancelled(source, cfdi.uuid):
            return f"La factura {cfdi.folio} está cancelada en el SAT."
        issued = diot._month_key(cfdi.issued)
        if cfdi.method == "PUE":
            where = "ya está en este mes con otro importe" if issued == source.month else f"su IVA entra en {month_label(issued)}"
            return f"La factura {cfdi.folio} es PUE del {cfdi.issued:%d/%m/%Y}: por fecha de factura {where}."
        others = [f"{complement.folio or complement.uuid[:8]} con pago del {paid:%d/%m/%Y}"
                  for complement, paid in sorted(payments.get(cfdi.uuid, []), key=lambda pair: pair[1])]
        if not others:
            return f"La factura {cfdi.folio} es PPD del {cfdi.issued:%d/%m/%Y} y no tiene complemento de pago vigente: falta emitirlo o descargarlo."
        return f"La factura {cfdi.folio} es PPD y su complemento es {'; '.join(others[:4])}."

    def why_app(item: Item) -> str:
        one = item.source
        if one.kind == INVOICE:
            return f"Factura PUE del {one.cfdi.issued:%d/%m/%Y} sin cobro registrado en el mes por contabilidad."
        return f"Complemento {one.cfdi.folio} con pago del {one.paid:%d/%m/%Y} sin registro en el mes por contabilidad."

    return taxes._mismatches(
        list(items.values()), taxes._postings(source.ledger, tax_sources.VAT_CHARGED), "XML", ONLY_XML, lambda item: item.source.paid,
        why_books, why_app, taxes._invoice_finder(source.issued.values()))


def _withheld_differences(source: Taxes, key: str) -> list[Mismatch]:
    field_ = "ret_iva" if key == VAT_KEPT else "ret_isr"
    groups = {ISR_TEN: (FEES, RENT), ISR_RESICO: (RESICO,)}.get(key, (FEES, RENT, RESICO))
    items = [Item(one.entry.cfdi.folio, one.entry.invoice, one.entry.cfdi.issuer_name, one.entry.amounts[field_], one.entry)
             for one in source.withholdings if one.group in groups]
    entries = {entry.invoice: entry for entry in source.sheet.entries}

    def why_books(cfdi: Cfdi | None, posted: Decimal) -> str:
        if cfdi is None:
            return "No se encontró una factura descargada con ese proveedor y folio."
        entry = entries.get(cfdi.uuid)
        if entry is None:
            return f"La factura {cfdi.folio} es del {cfdi.issued:%d/%m/%Y} y no tiene pago en el mes."
        state = "falta validarla en la DIOT" if entry.enters is None else "no entra en la DIOT del mes"
        return f"La factura {cfdi.folio} {state}: {entry.reason}" if not entry.enters else (
            f"La factura {cfdi.folio} sí entra en la DIOT, pero su XML trae otro importe de retención en este renglón.")

    return taxes._mismatches(
        items, taxes._postings(source.ledger, BOOKS[key]), "DIOT", taxes.ONLY_DIOT,
        lambda item: item.source.paid or item.source.cfdi.issued, why_books,
        lambda item: taxes._why_only_diot(source.sheet, item.source) or "Contabilidad no tiene la retención en el mes.",
        taxes._invoice_finder(source.sheet.received.values()))


# ----------------------------------------------------------------------
# Validación
# ----------------------------------------------------------------------


def _app_amounts(source: Taxes) -> dict[str, Decimal]:
    lines = {line.key: line for line in source.lines if line.key}

    def withheld(name: str, groups: tuple[str, ...]) -> Decimal:
        return sum((one.entry.amounts[name] for one in source.withholdings if one.group in groups), ZERO)

    return {
        CHARGED: lines["iva_cobrado"].xml, CREDIT: lines["iva_acreditable"].xml,
        VAT_KEPT: withheld("ret_iva", (FEES, RENT, RESICO)), ISR_TEN: withheld("ret_isr", (FEES, RENT)),
        ISR_RESICO: withheld("ret_isr", (RESICO,)),
    }


def _state(row: Row, waiting: bool) -> str:
    if row.declared is None:
        return NO_AMOUNT if row.app or row.ledger else MATCHES
    if all(value is None or abs(value) <= TOLERANCE for value in (row.against_ledger, row.against_app)):
        return MATCHES
    return PENDING if waiting else REVIEW


def differences(source: Taxes) -> dict[str, list[Mismatch]]:
    """Las partidas de cada renglón en que contabilidad no es igual a los XML o a la DIOT."""

    if not source.ledger:
        return {}
    found = {}
    for key, kind in BOOKS.items():
        if kind in source.ledger.totals:
            found[key] = (_charged_differences(source) if key == CHARGED else source.mismatches if key == CREDIT
                          else _withheld_differences(source, key))
    return {key: items for key, items in found.items() if items}


def check(source: Taxes, declared: dict[str, Decimal], presented: TaxReturn | None = None, today: date | None = None,
          found: dict[str, list[Mismatch]] | None = None, resico_rows: list[resico.Row] | None = None, xml_warning: str = "") -> Check:
    """
    Compara lo declarado del mes. Con presented=None son los importes que se
    van a declarar; found y resico_rows evitan volver a calcular lo que no cambia.
    xml_warning es lo que está por corregir en los XML del mes.
    """

    result = Check(source.rfc, source.month, presented, differences=differences(source) if found is None else found)
    result.resico = [row for row in (resico.of_month(source.sheet) if resico_rows is None else resico_rows) if row.wrong]
    app = _app_amounts(source)
    books = {key: source.ledger.totals.get(kind) for key, kind in BOOKS.items()} if source.ledger else dict.fromkeys(BOOKS)
    kept = next((line.xml or ZERO for line in source.lines if line.key == "iva_retenido_clientes"), ZERO)
    app[NET] = pesos(app[CHARGED]) - pesos(app[CREDIT]) - pesos(kept)
    has_net = books[CHARGED] is not None and books[CREDIT] is not None
    books[NET] = pesos(books[CHARGED]) - pesos(books[CREDIT]) - pesos(kept) if has_net else None
    declared = dict(declared)
    if CHARGED in declared and CREDIT in declared:
        retained = presented.get("iva_retenido_clientes") if presented else None
        declared[NET] = declared[CHARGED] - declared[CREDIT] - (pesos(kept) if retained is None else retained)
    waiting = any(entry.vat or entry.amounts["ret_iva"] or entry.amounts["ret_isr"] for entry in source.sheet.pending)
    for key, concept in ROWS.items():
        row = Row(key, concept, declared.get(key), books[key], app[key])
        row.state = _state(row, waiting and key != CHARGED)
        result.rows.append(row)

    rows = {row.key: row for row in result.rows}
    ten, low = rows[ISR_TEN], rows[ISR_RESICO]
    if ten.declared is not None and low.declared is None and low.app:
        # La declaración de una hoja lleva a veces los dos en el mismo renglón.
        sums = [ten.app + low.app] + ([ten.ledger + low.ledger] if None not in (ten.ledger, low.ledger) else [])
        if all(abs(ten.declared - pesos(value)) <= TOLERANCE for value in sums):
            ten.state = low.state = TOGETHER
    result.notes = _notes(source, result, declared)
    result.pending = [*_pending(source, result, today or date.today()), *([xml_warning] if xml_warning else [])]
    return result


def _notes(source: Taxes, result: Check, declared: dict[str, Decimal]) -> list[str]:
    notes: list[str] = []
    rows = {row.key: row for row in result.rows}
    if source.ledger:
        for key in (CHARGED, CREDIT):
            closed, row = source.ledger.closings.get(BOOKS[key]), rows[key]
            if closed is None or row.ledger is None or abs(closed - row.ledger) <= TOLERANCE:
                continue
            text = (f"{row.concept}: la póliza de cierre canceló {closed:,.2f} y los movimientos del mes suman {row.ledger:,.2f}: "
                    f"{abs(closed - row.ledger):,.2f} {'se agregaron' if row.ledger > closed else 'se quitaron'} o cambiaron después del cierre.")
            if row.declared is not None and abs(row.declared - closed) <= TOLERANCE:
                text += " Lo declarado es el importe del cierre."
            notes.append(text)
    for key, found in result.differences.items():
        row = rows[key]
        gap = row.ledger - row.app
        if abs(gap) <= TOLERANCE:
            continue
        sides: dict[str, list[Decimal]] = {}
        for item in found:
            sides.setdefault(item.side, []).append(item.vat)
        parts = [f"{side[0].lower()}{side[1:]} {len(values)} ({sum(values, ZERO):,.2f})" for side, values in sides.items()]
        where = "los XML" if key == CHARGED else "la DIOT"
        notes.append(f"{row.concept}: contabilidad menos {where} da {gap:,.2f}: {', '.join(parts)}. "
                     f"El detalle está en «{SHEETS[key]}».")
    if result.presented is not None:
        _, explained = taxes.compare(source, result.presented)
        notes += [text for text in explained if text.startswith(("IVA cobrado:", "Emitidos:")) or "que no entra en la DIOT" in text]
    if rows[ISR_TEN].state == TOGETHER:
        notes.append(f"ISR retenido: se declararon juntos {rows[ISR_TEN].declared:,.0f} = 10% {rows[ISR_TEN].app:,.2f} + RESICO "
                     f"{rows[ISR_RESICO].app:,.2f}. Confirme si RESICO debía ir en su propio renglón.")
    for row in result.rows:
        if result.presented and row.state == NO_AMOUNT and row.key != NET:
            notes.append(f"{row.concept}: la declaración cargada no lo trae (contabilidad {row.ledger or ZERO:,.2f}; {'XML' if row.key == CHARGED else 'DIOT'} {row.app:,.2f}).")
    return notes


def _pending(source: Taxes, result: Check, today: date) -> list[str]:
    found: list[str] = []
    if source.month >= f"{today:%Y-%m}":
        found.append(f"{month_label(source.month).capitalize()} todavía no termina: pueden faltar XML y pólizas.")
    if source.ledger is None or not source.ledger.totals:
        found.append("No hay auxiliares de contabilidad para este mes.")
    else:
        missing = [ROWS[key] for key, kind in BOOKS.items() if kind not in source.ledger.totals]
        if missing:
            found.append(f"Los auxiliares no traen la cuenta de: {', '.join(missing)}.")
    # Lo de nómina se ve en «Impuestos», no aquí.
    found += [text for text in source.warnings if not text.startswith(("Sin visor de nóminas", "El visor de nóminas", "Sin auxiliares"))]
    found += resico.summary(result.resico)
    found += source.sheet.duplicates
    return found


def prepare(base: Path | str, rfc: str, month: str, payments_file=None, diot_folder: Path | None = None,
            ledger_files: list[str] | None = None, company: str = "", sheet: diot.Worksheet | None = None) -> Taxes:
    """Lee lo del mes: XML, decisiones de la DIOT y auxiliares."""

    return taxes.prepare(base, rfc, month, payments_file, diot_folder, None, ledger_files, company, BACK, sheet)


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------


def write_excel(result: Check, source: Taxes, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    page = book.active
    page.title = "Validar IVA"
    diot._header(page, ["Concepto", "Declarado" if result.presented else "Por declarar", "Contabilidad", "XML o DIOT",
                        "Declarado - contabilidad", "Declarado - XML o DIOT", "Estado"],
                 {1: 48, 2: 18, 3: 18, 4: 18, 5: 20, 6: 20, 7: 18})
    for row in result.rows:
        page.append([row.concept, row.declared, row.ledger, row.app, row.against_ledger, row.against_app, row.state])
        cells = page[page.max_row]
        for cell in cells[1:6]:
            cell.number_format = MONEY
        for cell, value in ((cells[4], row.against_ledger), (cells[5], row.against_app)):
            taxes._mark(cell, value)
        cells[6].font = taxes.GOOD if row.state in (MATCHES, TOGETHER) else taxes.BAD
        if row.key == NET:
            for cell in cells[:4]:
                cell.font = BOLD
    page.auto_filter.ref = page.dimensions

    page = book.create_sheet("Qué revisar")
    diot._header(page, ["Tipo", "Detalle"], {1: 26, 2: 160})
    for text in result.pending:
        page.append(["Falta", text])
    for text in result.notes:
        page.append(["Diferencia", text])
    if result.presented is not None:
        when = datetime.fromisoformat(result.presented.presented)
        page.append(["Declaración", f"{result.presented.kind}, operación {result.presented.operation}, presentada el {when:%d/%m/%Y %H:%M}."])
    else:
        page.append(["Declaración", "Validación antes de presentar, con los importes capturados."])
    page.auto_filter.ref = page.dimensions

    for key, found in result.differences.items():
        page = book.create_sheet(SHEETS[key])
        app = "XML" if key == CHARGED else "DIOT"
        diot._header(page, ["Dónde está", "Fecha", "Póliza o folio", "Descripción o nombre", f"Efecto (contabilidad - {app})", "Detalle"],
                     {1: 22, 3: 24, 4: 50, 5: 20, 6: 110})
        for item in found:
            page.append([item.side, item.day, item.reference, item.name, item.vat, item.detail])
        page.append(["TOTAL", None, None, None, sum((item.vat for item in found), ZERO)])
        for cell in page[page.max_row]:
            cell.font = BOLD
        taxes._money(page, [4], (1,))
    if result.resico:
        resico.write_rows(book.create_sheet("RESICO por revisar"), result.resico)
    book.save(output)
    return output

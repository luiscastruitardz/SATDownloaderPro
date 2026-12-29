"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/taxes.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Cédula mensual para llenar la declaración de IVA, retenciones de IVA,
    retenciones de ISR e ISR por sueldos, y comparativa contra la
    declaración ya presentada.

    Todo va por fecha de pago:
    - IVA cobrado: facturas PUE emitidas por su fecha y complementos por la
      fecha de pago, aunque se timbren después.
    - IVA acreditable y retenciones a proveedores: lo validado en la DIOT.
    - ISR por sueldos: fecha de pago del recibo de nómina.

    Los criterios están en docs/impuestos.md.
===============================================================================
"""

from __future__ import annotations

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from reports import diot, tax_sources
from reports.diot import CREDIT, MONEY, ZERO, Cfdi, Entry, Worksheet, _local, month_label
from reports.missing_xml import metadata_folder, saved_metadata
from reports.tax_return import TaxReturn
from reports.tax_sources import Ledger, Movement, PayrollView

PESO = Decimal("1")
TOLERANCE = Decimal("1")
"""La declaración va en pesos cerrados."""
RESICO_LIMIT = Decimal("0.05")
FEES, RENT, RESICO = "Servicios profesionales", "Arrendamiento", "RESICO (1.25%)"


def pesos(value: Decimal) -> Decimal:
    return value.quantize(PESO, rounding=ROUND_HALF_UP)


# ----------------------------------------------------------------------
# Emitidos
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Receipt:
    """Recibo de nómina."""

    uuid: str
    paid: date | None
    worker: str
    perceptions: Decimal
    exempt: Decimal
    isr: Decimal


@dataclass(slots=True)
class Collected:
    """Una factura PUE, un documento pagado o una nota de crédito emitidos."""

    kind: str
    cfdi: Cfdi
    paid: date | None
    invoice: str
    amounts: dict[str, Decimal]
    folio: str = ""
    """Folio de la factura cobrada."""


INVOICE, PAYMENT, ISSUED_CREDIT = "Factura PUE", "Complemento de pago", "Nota de crédito"


def _previous(month: str, back: int = 1) -> str:
    year, number = (int(part) for part in month.split("-"))
    year, number = divmod(year * 12 + number - 1 - back, 12)
    return f"{year}-{number + 1:02d}"


def read_issued(path: Path, rfc: str) -> Cfdi | Receipt | None:
    root = diot.read_root(path)
    if root is None:
        return None
    if root.get("TipoDeComprobante", "").upper() != "N":
        return diot.parse_cfdi(root, path, rfc, issued=True)
    issuer = diot._child(root, "Emisor")
    payroll = next((node for node in root.iter() if _local(node) == "Nomina"), None)
    if payroll is None or issuer is None or issuer.get("Rfc", "").upper() != rfc:
        return None
    perceptions = diot._child(payroll, "Percepciones")
    # ISR neto, como lo calcula el visor del SAT: lo retenido menos lo devuelto al trabajador.
    withheld = sum((diot._dec(node.get("Importe")) for node in payroll.iter()
                    if _local(node) == "Deduccion" and node.get("TipoDeduccion") == "002"), ZERO)
    returned = sum((diot._dec(node.get("Importe")) for node in payroll.iter()
                    if _local(node) == "OtroPago" and node.get("TipoOtroPago") == "001"), ZERO)
    return Receipt(
        uuid=diot.stamp_uuid(root), paid=diot._date(payroll.get("FechaPago", "")),
        worker=diot._child(root, "Receptor").get("Rfc", ""),
        perceptions=diot._dec(payroll.get("TotalPercepciones")),
        exempt=diot._dec(perceptions.get("TotalExento")) if perceptions is not None else ZERO,
        isr=withheld - returned,
    )


def collect_issued(folder: Path, rfc: str, month: str, workers: int = 16, back: int = 1) -> tuple[dict[str, Cfdi], list[Receipt]]:
    """
    Emitidos desde el mes anterior (un recibo puede timbrarse antes de
    pagarse) y hasta hoy (un complemento puede timbrarse meses después).
    """

    since = _previous(month, back)
    files = [path for path in folder.rglob("*.xml")
             if "Error" not in (parts := path.relative_to(folder).parts) and (len(parts) < 2 or parts[0] >= since)]
    with ThreadPoolExecutor(workers) as pool:
        read = list(pool.map(lambda path: read_issued(path, rfc), files))
    cfdis: dict[str, Cfdi] = {}
    receipts: dict[str, Receipt] = {}
    for item in read:
        if isinstance(item, Receipt):
            receipts.setdefault(item.uuid, item)
        elif item is not None:
            cfdis.setdefault(item.uuid, item)
    return cfdis, list(receipts.values())


def _collected(cfdis: dict[str, Cfdi], month: str) -> tuple[list[Collected], list[Collected]]:
    """Lo del mes y, aparte, los complementos timbrados en el mes con fecha de pago de otro."""

    found, outside = [], []
    for cfdi in cfdis.values():
        issued_now = diot._month_key(cfdi.issued) == month
        if cfdi.kind == "I" and cfdi.method == "PUE" and issued_now:
            found.append(Collected(INVOICE, cfdi, cfdi.issued, cfdi.uuid, cfdi.amounts, cfdi.folio))
        elif cfdi.kind == "E" and issued_now:
            found.append(Collected(ISSUED_CREDIT, cfdi, cfdi.issued, cfdi.uuid, cfdi.amounts))
        elif cfdi.kind == "P":
            for payment in cfdi.payments:
                paid_now = diot._month_key(payment.paid) == month
                if not paid_now and not issued_now:
                    continue
                amounts = payment.amounts
                if amounts is None:
                    invoice = cfdis.get(payment.document)
                    amounts = (diot._scaled(invoice.amounts, payment.paid_amount / invoice.total)
                               if invoice is not None and invoice.total else diot._empty())
                (found if paid_now else outside).append(
                    Collected(PAYMENT, cfdi, payment.paid, payment.document, amounts, payment.folio))
    found.sort(key=lambda item: (item.kind != INVOICE, item.paid or date.min, item.cfdi.folio))
    return found, outside


def _by_cfdi(items) -> dict[str, list[Collected]]:
    groups: dict[str, list[Collected]] = defaultdict(list)
    for item in items:
        groups[item.cfdi.uuid].append(item)
    return groups


def _vat(items) -> Decimal:
    totals = _add(items)
    return totals["i16"] + totals["i8"]


def _add(items) -> dict[str, Decimal]:
    totals = diot._empty()
    for item in items:
        for name, value in item.amounts.items():
            totals[name] += value
    return {name: value.quantize(tax_sources.CENT, rounding=ROUND_HALF_UP) for name, value in totals.items()}


# ----------------------------------------------------------------------
# Cédula
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Line:
    """Un renglón de la declaración."""

    section: str
    concept: str
    amount: Decimal | None
    """Lo que se captura, en pesos cerrados."""
    xml: Decimal | None = None
    view: Decimal | None = None
    ledger: Decimal | None = None
    note: str = ""
    key: str = ""
    total: bool = False

    @property
    def difference(self) -> Decimal | None:
        """Contabilidad (o visor, si no hay contabilidad) menos XML."""

        other = self.ledger if self.ledger is not None else self.view
        return None if other is None or self.xml is None else other - self.xml


@dataclass(slots=True)
class Withholding:
    group: str
    entry: Entry

    @property
    def base(self) -> Decimal:
        return self.entry.value


@dataclass(slots=True)
class Mismatch:
    """Una partida que explica por qué el acreditable de contabilidad no es el de la DIOT."""

    side: str
    day: date | None
    reference: str
    name: str
    vat: Decimal
    """Efecto: contabilidad menos DIOT."""
    detail: str = ""


@dataclass(slots=True)
class Taxes:
    rfc: str
    month: str
    sheet: Worksheet
    collected: list[Collected] = field(default_factory=list)
    """Vigentes."""
    cancelled: list[tuple[Collected, str]] = field(default_factory=list)
    """Cancelados del mes y su fecha de cancelación."""
    outside: list[Collected] = field(default_factory=list)
    """Complementos vigentes timbrados en el mes con fecha de pago de otro."""
    receipts: list[Receipt] = field(default_factory=list)
    withholdings: list[Withholding] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    mismatches: list[Mismatch] = field(default_factory=list)
    metadata_rows: int = 0
    issued: dict[str, Cfdi] = field(default_factory=dict)
    """Los emitidos leídos, desde el mes anterior."""
    metadata: dict[str, dict] = field(default_factory=dict)
    ledger: Ledger | None = None

    def amount(self, key: str) -> Decimal:
        return next((line.amount or ZERO for line in self.lines if line.key == key), ZERO)


def _withholding_group(entry: Entry) -> str:
    isr, base = entry.amounts["ret_isr"], entry.value
    if isr and base and isr / base < RESICO_LIMIT:
        return RESICO
    return RENT if entry.operation == "06" else FEES


def build(
    sheet: Worksheet,
    cfdis: dict[str, Cfdi],
    receipts: list[Receipt],
    metadata: dict[str, dict] | None = None,
    view: PayrollView | None = None,
    ledger: Ledger | None = None,
) -> Taxes:
    metadata = metadata or {}
    month = sheet.month

    def cancelled(uuid: str) -> bool:
        return str(metadata.get(uuid, {}).get("Estatus", "1")).strip() == "0"

    result = Taxes(sheet.rfc, month, sheet, metadata_rows=len(metadata), issued=cfdis, metadata=metadata, ledger=ledger)
    everything, outside = _collected(cfdis, month)
    result.outside = [item for item in outside if not cancelled(item.cfdi.uuid)]
    result.collected = [item for item in everything if not cancelled(item.cfdi.uuid)]
    result.cancelled = [(item, str(metadata[item.cfdi.uuid].get("FechaCancelacion", "")).strip()[:16])
                        for item in everything if cancelled(item.cfdi.uuid)]
    result.receipts = [item for item in receipts if diot._month_key(item.paid) == month and not cancelled(item.uuid)]
    result.withholdings = [
        Withholding(_withholding_group(entry), entry) for entry in sheet.included
        if entry.amounts["ret_isr"] or entry.amounts["ret_iva"]
    ]
    books = ledger.totals if ledger else {}
    _vat_lines(result, books)
    _withholding_lines(result, books)
    _wage_lines(result, view, books)
    _warn(result, cfdis, metadata, view)
    if ledger and tax_sources.VAT_CREDIT in books:
        result.mismatches = _match_credit(sheet, ledger)
    return result


def _vat_lines(result: Taxes, books: dict[str, Decimal]) -> None:
    invoices = _add(item for item in result.collected if item.kind == INVOICE)
    payments = _add(item for item in result.collected if item.kind == PAYMENT)
    paid = _add(result.sheet.included)
    add = result.lines.append
    section = "IVA · cobrado a clientes"

    def both(name: str) -> Decimal:
        return invoices[name] + payments[name]

    add(Line(section, "Actos gravados a la tasa del 16%", pesos(both("b16")), both("b16"), key="cobrado_16",
             note=f"PUE {invoices['b16']:,.2f} + complementos {payments['b16']:,.2f}"))
    if both("b8"):
        add(Line(section, "Actos gravados a la tasa del 8%", pesos(both("b8")), both("b8"), key="cobrado_8"))
    add(Line(section, "Actos gravados a la tasa del 0% otros", pesos(both("b0")), both("b0"), key="cobrado_0"))
    add(Line(section, "Actos por los que no se paga el impuesto (exentos)", pesos(both("exe")), both("exe"), key="cobrado_exento"))
    add(Line(section, "Actos no objeto del impuesto", pesos(both("noobj")), both("noobj"), key="cobrado_no_objeto"))
    charged = both("i16") + both("i8")
    add(Line(section, "IVA a cargo", pesos(charged), charged, ledger=books.get(tax_sources.VAT_CHARGED), key="iva_cobrado",
             note=f"PUE {invoices['i16'] + invoices['i8']:,.2f} + complementos {payments['i16'] + payments['i8']:,.2f}", total=True))

    section = "IVA · pagado a proveedores"
    base16, base8 = paid["b16"] - paid["dev16"], paid["b8"] - paid["dev8"]
    source = "Lo validado en la DIOT del mes."
    add(Line(section, "Actos pagados a la tasa del 16%", pesos(base16), base16, key="pagado_16", note=source))
    if base8:
        add(Line(section, "Actos pagados con estímulo de región fronteriza (8%)", pesos(base8), base8, key="pagado_8"))
    add(Line(section, "Actos pagados a la tasa del 0%", pesos(paid["b0"]), paid["b0"], key="pagado_0"))
    add(Line(section, "Actos pagados exentos", pesos(paid["exe"]), paid["exe"], key="pagado_exento"))
    credit = paid["i16"] + paid["i8"]
    add(Line(section, "IVA acreditable", pesos(credit), credit, ledger=books.get(tax_sources.VAT_CREDIT),
             key="iva_acreditable", note=source, total=True))

    section = "IVA · determinación"
    kept = both("ret_iva")
    add(Line(section, "IVA retenido por clientes", pesos(kept), kept, key="iva_retenido_clientes"))
    net = pesos(charged) - pesos(credit) - pesos(kept)
    add(Line(section, "Cantidad a cargo" if net >= 0 else "Saldo a favor", abs(net), key="iva_a_cargo" if net >= 0 else "iva_a_favor",
             total=True, note="Antes del saldo a favor de meses anteriores: réstelo si tiene pendiente." if net > 0 else ""))


def _withholding_lines(result: Taxes, books: dict[str, Decimal]) -> None:
    add = result.lines.append
    section = "IVA retenciones"
    vat_items = [item for item in result.withholdings if item.entry.amounts["ret_iva"]]
    for group in (FEES, RENT, RESICO):
        items = [item for item in vat_items if item.group == group]
        if not items:
            continue
        totals = _add(item.entry for item in items)
        base, moved, kept = totals["b16"] + totals["b8"], totals["i16"] + totals["i8"], totals["ret_iva"]
        add(Line(section, f"{group} · valor de la contraprestación", pesos(base), base))
        add(Line(section, f"{group} · IVA trasladado", pesos(moved), moved))
        add(Line(section, f"{group} · IVA retenido", pesos(kept), kept))
    total = sum((item.entry.amounts["ret_iva"] for item in vat_items), ZERO)
    add(Line(section, "IVA retenido a enterar", pesos(total), total, ledger=books.get(tax_sources.VAT_WITHHELD),
             key="iva_retenido", total=True, note="Retenciones de facturas pagadas en el mes."))

    section = "ISR retenciones"
    sums = {group: sum((item.entry.amounts["ret_isr"] for item in result.withholdings if item.group == group), ZERO)
            for group in (FEES, RENT, RESICO)}
    bases = {group: sum((item.base for item in result.withholdings if item.group == group and item.entry.amounts["ret_isr"]), ZERO)
             for group in sums}
    fees_book = books.get(tax_sources.ISR_FEES)
    # La cuenta del 10% lleva juntos honorarios y arrendamiento: se compara con la suma.
    add(Line(section, f"{FEES} (10%)", pesos(sums[FEES]), sums[FEES], ledger=None if sums[RENT] else fees_book,
             note=f"Base {bases[FEES]:,.2f}" if sums[FEES] else ""))
    if sums[RENT]:
        add(Line(section, f"{RENT} (10%)", pesos(sums[RENT]), sums[RENT], note=f"Base {bases[RENT]:,.2f}"))
        add(Line(section, "Suma del 10%", pesos(sums[FEES] + sums[RENT]), sums[FEES] + sums[RENT], ledger=fees_book))
    add(Line(section, RESICO, pesos(sums[RESICO]), sums[RESICO], ledger=books.get(tax_sources.ISR_RESICO),
             note=f"Base {bases[RESICO]:,.2f}" if sums[RESICO] else ""))
    total = sum(sums.values(), ZERO)
    known = [books[kind] for kind in (tax_sources.ISR_FEES, tax_sources.ISR_RESICO) if kind in books]
    add(Line(section, "ISR retenido a enterar", pesos(total), total, ledger=sum(known, ZERO) if known else None,
             key="isr_retenido", total=True, note="Facturas pagadas en el mes. Va en declaración aparte de la de IVA."))


def _wage_lines(result: Taxes, view: PayrollView | None, books: dict[str, Decimal]) -> None:
    add = result.lines.append
    section = "ISR retenciones por salarios"
    receipts = result.receipts
    paid = sum((item.perceptions for item in receipts), ZERO)
    exempt = sum((item.exempt for item in receipts), ZERO)
    isr = sum((item.isr for item in receipts), ZERO)
    workers = Decimal(len({item.worker for item in receipts}))

    def line(concept, value, seen, key, ledger=None, total=False, note=""):
        add(Line(section, concept, pesos(value), value, seen, ledger, note, key, total))

    line("Número de trabajadores", workers, Decimal(view.workers) if view else None, "trabajadores")
    line("Pagos de sueldos", paid, view.paid if view else None, "sueldos", books.get(tax_sources.WAGES))
    line("Pagos exentos de sueldos", exempt, view.exempt if view else None, "sueldos_exentos")
    line("ISR retenido por sueldos", isr, view.isr if view else None, "isr_sueldos", books.get(tax_sources.ISR_WAGES), True,
         "Recibos de nómina con fecha de pago en el mes.")


def _warn(result: Taxes, cfdis: dict[str, Cfdi], metadata: dict[str, dict], view: PayrollView | None) -> None:
    warn = result.warnings.append
    month = month_label(result.month)
    if not result.metadata_rows:
        warn("Sin metadata de emitidos: no se quitaron los cancelados. Descárguela antes de declarar.")
    else:
        missing = {item.cfdi.folio or item.cfdi.uuid for item in result.collected if item.cfdi.uuid not in metadata}
        if missing:
            warn(f"La metadata no trae {len(missing)} comprobante(s) emitidos ({', '.join(sorted(missing)[:8])}): "
                 "descárguela de nuevo para saber si siguen vigentes.")
    if result.sheet.source == "XML":
        warn("La DIOT no tiene control de pagos: las PUE se tomaron por su fecha de factura, no por su fecha de pago.")
    if result.sheet.pending:
        vat = sum((entry.vat for entry in result.sheet.pending), ZERO)
        warn(f"Faltan {len(result.sheet.pending)} factura(s) por validar en la DIOT, con IVA de {vat:,.2f}: no están en el acreditable.")
    kept = [entry for entry in result.sheet.entries if not entry.enters and (entry.amounts["ret_isr"] or entry.amounts["ret_iva"])]
    if kept:
        warn(f"{len(kept)} factura(s) con retención no entran en la DIOT del mes: {', '.join(sorted({entry.cfdi.issuer_name for entry in kept})[:5])}.")

    # Complementos cancelados: si nada los sustituye, el cobro se queda sin comprobante.
    alive = {payment.document for cfdi in cfdis.values() if cfdi.kind == "P"
             and str(metadata.get(cfdi.uuid, {}).get("Estatus", "1")).strip() != "0" for payment in cfdi.payments}
    gone: dict[str, list[Collected]] = defaultdict(list)
    when: dict[str, str] = {}
    for item, day in result.cancelled:
        if item.kind == PAYMENT:
            gone[item.cfdi.uuid].append(item)
            when[item.cfdi.uuid] = day
    for uuid, items in gone.items():
        lost = {item.invoice for item in items} - alive
        if lost:
            vat = _add(items)["i16"]
            warn(f"El complemento {items[0].cfdi.folio} está cancelado desde el {when[uuid]} y {len(lost)} de sus facturas no tienen otro "
                 f"complemento vigente (IVA {vat:,.2f}): si el cliente sí pagó, falta el que lo sustituya.")

    earlier = _by_cfdi(item for item in result.outside if item.paid and diot._month_key(item.paid) < result.month)
    if earlier:
        folios = sorted(f"{items[0].cfdi.folio} (pago {items[0].paid:%d/%m/%Y})" for items in earlier.values())
        more = f" y {len(folios) - 8} más" if len(folios) > 8 else ""
        warn(f"{len(earlier)} complemento(s) se timbraron en {month} con fecha de pago de meses anteriores, IVA "
             f"{_vat(item for items in earlier.values() for item in items):,.2f}: {', '.join(folios[:8])}{more}. No entran aquí: "
             "revise que estén en la declaración de su mes de pago, o que la fecha de pago no esté mal capturada.")

    groups: dict[tuple, set[str]] = defaultdict(set)
    for items in _by_cfdi(item for item in result.collected if item.kind == PAYMENT).values():
        content = tuple(sorted((item.invoice, item.paid, item.amounts["b16"] + item.amounts["b0"] + item.amounts["noobj"]) for item in items))
        groups[content].add(items[0].cfdi.folio or items[0].cfdi.uuid)
    for folios in groups.values():
        if len(folios) > 1:
            warn(f"Los complementos {' y '.join(sorted(folios))} pagan las mismas facturas con los mismos importes: revise si uno está duplicado.")

    credit = [item for item in result.collected if item.kind == ISSUED_CREDIT]
    if credit:
        totals = _add(credit)
        warn(f"Hay {len(credit)} nota(s) de crédito emitidas en {month} (base {totals['b16']:,.2f}, IVA {totals['i16']:,.2f}) "
             "que no se restaron: decida si disminuyen el IVA cobrado.")
    if view is not None:
        isr = result.amount("isr_sueldos")
        if abs(view.isr - isr) > TOLERANCE or abs(view.paid - result.amount("sueldos")) > TOLERANCE:
            warn("El visor de nóminas no coincide con los recibos descargados: vuelva a bajar el visor o revise si faltan XML de nómina.")


ONLY_BOOKS, ONLY_DIOT, OTHER_AMOUNT, CENTS = "Solo en contabilidad", "Solo en la DIOT", "Importe distinto", "Centavos"


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[A-Z0-9]+", text.upper()))


def _code(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


@dataclass(slots=True, eq=False)
class Posting:
    """Un movimiento del auxiliar con lo que suma al impuesto."""

    move: Movement
    amount: Decimal
    tokens: set[str]
    words: set[str]


@dataclass(slots=True, eq=False)
class Item:
    """Lo que un comprobante suma al impuesto."""

    folio: str
    uuid: str
    name: str
    amount: Decimal
    source: Entry | Collected


def _mentions(posting: Posting, folio: str, uuid: str = "") -> bool:
    """
    La póliza trae el folio de la factura («…-OFICINA-A382 PARTNET»), en su
    columna o en el concepto; sin folio, contabilidad anota el folio fiscal.
    """

    reference = _code(posting.move.reference)
    if reference and (reference == _code(folio) or (len(reference) >= 4 and uuid and uuid.upper().startswith(reference))
                      or (len(reference) >= 4 and uuid and uuid.upper().endswith(reference))):
        return True
    folio = folio.upper()
    digits = re.sub(r"\D", "", folio)
    return len(digits) >= 3 and (folio in posting.tokens or digits in posting.tokens)


def _postings(ledger: Ledger, kind: str) -> list[Posting]:
    found = []
    for move in ledger.movements.get(kind, []):
        value = tax_sources.effect(kind, move)
        if value:
            found.append(Posting(move, value, _tokens(move.text), set(_words(move.text))))
    return found


def _pair(items: list[Item], postings: list[Posting]) -> tuple[list[Item], list[Posting], list[tuple[Item, list[Posting]]], Decimal]:
    """
    Empareja comprobantes con pólizas: primero por folio, porque una factura
    puede ir en varias pólizas, y después por importe. Devuelve lo que queda
    de cada lado, lo que coincide en folio pero no en importe, y los centavos.
    """

    items, postings = [item for item in items if abs(item.amount) >= tax_sources.CENT], list(postings)
    different: list[tuple[Item, list[Posting]]] = []
    cents = ZERO

    def total(found: list[Posting]) -> Decimal:
        return sum((posting.amount for posting in found), ZERO)

    def take(item: Item, found: list[Posting]) -> None:
        items.remove(item)
        for posting in found:
            postings.remove(posting)

    def same_name(item: Item, posting: Posting) -> bool:
        name = _words(item.name)
        return bool(name) and name[0] in posting.words

    by_folio = {id(item): [posting for posting in postings if _mentions(posting, item.folio, item.uuid)] for item in items}

    def left(item: Item) -> list[Posting]:
        return [posting for posting in by_folio[id(item)] if posting in alive]

    # Del más seguro al menos seguro.
    for rule in ("suma", "proveedor", "una", "importe y nombre", "importe"):
        for item in list(items):
            alive = set(postings)
            found: list[Posting] = []
            if rule == "suma":
                found = left(item)
            elif rule == "proveedor":
                found = [posting for posting in left(item) if same_name(item, posting)]
            elif rule == "una":
                found = [posting for posting in left(item) if abs(posting.amount - item.amount) <= TOLERANCE][:1]
            else:
                found = [posting for posting in postings if abs(posting.amount - item.amount) <= tax_sources.CENT
                         and (rule == "importe" or same_name(item, posting))][:1]
            if found and abs(total(found) - item.amount) <= TOLERANCE:
                cents += total(found) - item.amount
                take(item, found)
    for item in list(items):
        # Con importe distinto, además del folio debe coincidir el nombre.
        alive = set(postings)
        found = [posting for posting in left(item) if same_name(item, posting)]
        if found:
            different.append((item, found))
            take(item, found)
    return items, postings, different, cents


def _mismatches(items: list[Item], postings: list[Posting], app: str, only_app: str, day_of, why_books, why_app, find_invoice) -> list[Mismatch]:
    """Las partidas que suman la diferencia entre contabilidad y los comprobantes."""

    alone, posted, different, cents = _pair(items, postings)
    result: list[Mismatch] = []
    for item, found in different:
        value = sum((posting.amount for posting in found), ZERO)
        result.append(Mismatch(OTHER_AMOUNT, found[0].move.day, item.folio, item.name, value - item.amount,
                               f"Contabilidad {value:,.2f}; {app} {item.amount:,.2f}."))
    groups: dict[str, tuple[Cfdi | None, list[Posting]]] = {}
    for index, posting in enumerate(posted):
        invoice = find_invoice(posting)
        groups.setdefault(invoice.uuid if invoice else str(index), (invoice, []))[1].append(posting)
    for invoice, found in groups.values():
        value = sum((posting.amount for posting in found), ZERO)
        result.append(Mismatch(ONLY_BOOKS, found[0].move.day, ", ".join(dict.fromkeys(posting.move.policy for posting in found)),
                               found[0].move.text, value, why_books(invoice, value)))
    for item in alone:
        result.append(Mismatch(only_app, day_of(item), item.folio or item.uuid, item.name, -item.amount, why_app(item)))
    if abs(cents) >= tax_sources.CENT:
        result.append(Mismatch(CENTS, None, "", "Redondeos de las partidas que sí coinciden", cents))
    for item in result:
        item.vat = item.vat.quantize(tax_sources.CENT, rounding=ROUND_HALF_UP)
    order = (ONLY_BOOKS, only_app, OTHER_AMOUNT, CENTS)
    return sorted((item for item in result if item.vat), key=lambda item: (order.index(item.side), -abs(item.vat)))


def _invoice_finder(cfdis):
    """Busca la factura que menciona una póliza, por folio y contraparte o por folio fiscal."""

    by_token: dict[str, list[Cfdi]] = defaultdict(list)
    for cfdi in cfdis:
        if cfdi.kind == "I":
            folio = cfdi.folio.upper()
            for key in {_code(folio), re.sub(r"\D", "", folio), cfdi.uuid[:6].upper()} - {""}:
                by_token[key].append(cfdi)

    def find(posting: Posting) -> Cfdi | None:
        keys = posting.tokens | {_code(posting.move.reference)}
        for cfdi in (cfdi for key in keys for cfdi in by_token.get(key, ())):
            name = _words(cfdi.issuer_name)
            if name and name[0] in posting.words and _mentions(posting, cfdi.folio, cfdi.uuid):
                return cfdi
        return None

    return find


def _match_credit(sheet: Worksheet, ledger: Ledger) -> list[Mismatch]:
    """Auxiliar de IVA acreditable contra la DIOT. Los efectos suman la diferencia entre los dos."""

    included = {entry.invoice for entry in sheet.included}
    items = [Item(entry.cfdi.folio, entry.invoice, entry.cfdi.issuer_name, entry.vat, entry) for entry in sheet.included]
    return _mismatches(
        items, _postings(ledger, tax_sources.VAT_CREDIT), "DIOT", ONLY_DIOT,
        lambda item: item.source.paid or item.source.cfdi.issued,
        lambda cfdi, posted: _why_only_books(sheet, cfdi, posted),
        lambda item: _why_only_diot(sheet, item.source),
        _invoice_finder(cfdi for cfdi in sheet.received.values() if cfdi.uuid not in included),
    )


def _why_only_diot(sheet: Worksheet, entry: Entry) -> str:
    if entry.paid and diot._month_key(entry.paid) < sheet.month:
        return (f"Se pagó el {entry.paid:%d/%m/%Y} y la factura es del {entry.cfdi.issued:%d/%m/%Y}: entra en "
                f"{month_label(sheet.month)}. Revise que contabilidad no la haya acreditado en {month_label(diot._month_key(entry.paid))}.")
    return entry.reason


def _words(text: str) -> list[str]:
    return tax_sources.plain(re.sub(r"[^\w]+", " ", text)).split()


def _why_only_books(sheet: Worksheet, cfdi: Cfdi | None, posted: Decimal) -> str:
    if cfdi is None:
        return "No se encontró una factura descargada con ese proveedor y folio."
    vat = cfdi.amounts["i16"] + cfdi.amounts["i8"]
    part = "" if abs(vat - posted) <= TOLERANCE else f" El IVA de la factura es {vat:,.2f}."
    issued = diot._month_key(cfdi.issued)
    if issued > sheet.month:
        return (f"La factura {cfdi.folio} es del {cfdi.issued:%d/%m/%Y}: en la DIOT entra en {month_label(issued)}. "
                f"Si ya se acreditó aquí, no la repita en ese mes.{part}")
    entry = next((entry for entry in sheet.entries if entry.invoice == cfdi.uuid), None)
    why = entry.reason if entry else f"es del {cfdi.issued:%d/%m/%Y} y no tiene pago en el mes."
    return f"La factura {cfdi.folio} no entra en la DIOT del mes: {why}{part}"


def prepare(
    base: Path | str,
    rfc: str,
    month: str,
    payments_file: Path | str | None = None,
    diot_folder: Path | None = None,
    view_file: Path | str | None = None,
    ledger_files: list[str] | None = None,
    company: str = "",
    back: int = 1,
    sheet: Worksheet | None = None,
) -> Taxes:
    """Lee todo lo del mes. Un visor o auxiliar que no sirve se avisa y no detiene la cédula."""

    base, rfc = Path(base), rfc.upper()
    sheet = sheet or diot.prepare(base, rfc, month, payments_file, diot_folder)
    cfdis, receipts = collect_issued(base / "Emitidos" / rfc, rfc, month, back=back)
    _, metadata = saved_metadata(metadata_folder(base, "Emitidos", rfc))
    problems: list[str] = []
    view = ledger = None
    if view_file:
        try:
            view = tax_sources.read_payroll_view(view_file, rfc, month)
            if view is None:
                problems.append(f"{Path(view_file).name} todavía no trae {month_label(month)}: baje de nuevo el visor de nóminas.")
        except (OSError, ValueError) as error:
            problems.append(f"Visor de nóminas: {error}")
    else:
        problems.append("Sin visor de nóminas: el ISR por sueldos sale solo de los XML.")
    if ledger_files:
        try:
            ledger = tax_sources.read_ledger(list(ledger_files), month, company)
            if not ledger.totals:
                problems.append(f"Los auxiliares no traen cuentas de impuestos con movimientos en {month_label(month)}.")
        except (OSError, ValueError) as error:
            problems.append(f"Auxiliares: {error}")
    else:
        problems.append("Sin auxiliares de contabilidad: no hay contra qué comparar las retenciones.")
    result = build(sheet, cfdis, receipts, metadata, view, ledger)
    result.warnings = problems + result.warnings
    return result


# ----------------------------------------------------------------------
# Comparativa contra la declaración presentada
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Check:
    section: str
    concept: str
    sat: Decimal | None
    """Prellenado del SAT."""
    declared: Decimal | None
    app: Decimal
    ledger: Decimal | None
    total: bool = False

    @property
    def difference(self) -> Decimal | None:
        return None if self.declared is None else self.declared - self.app


CHECKS = {
    "cobrado_16", "cobrado_0", "cobrado_exento", "cobrado_no_objeto", "iva_cobrado", "pagado_16", "pagado_8", "pagado_0",
    "pagado_exento", "iva_acreditable", "iva_retenido_clientes", "iva_retenido", "trabajadores", "sueldos",
    "sueldos_exentos", "isr_sueldos",
}


def compare(taxes: Taxes, presented: TaxReturn) -> tuple[list[Check], list[str]]:
    """Renglón por renglón, y lo que explica las diferencias."""

    checks: list[Check] = []
    for line in taxes.lines:
        if line.key in CHECKS:
            checks.append(Check(line.section, line.concept, presented.sat(line.key), presented.get(line.key),
                                line.amount or ZERO, line.ledger, line.total))
        elif line.key in ("iva_a_cargo", "iva_a_favor"):
            charge, favor = presented.get("iva_a_cargo"), presented.get("iva_a_favor")
            applied = presented.get("saldo_aplicado") or ZERO
            # Se compara antes del saldo a favor aplicado, que la cédula no conoce.
            declared = None if charge is None and favor is None else (charge or ZERO) + applied - (favor or ZERO)
            app = (line.amount or ZERO) * (1 if line.key == "iva_a_cargo" else -1)
            checks.append(Check(line.section, "IVA a cargo (o a favor, en negativo), antes de saldos a favor", None, declared, app, None, True))
        elif line.key == "isr_retenido":
            parts = [value for key in ("isr_honorarios", "isr_arrendamiento", "isr_resico") if (value := presented.get(key)) is not None]
            checks.append(Check(line.section, line.concept, None, sum(parts, ZERO) if parts else None, line.amount or ZERO, line.ledger, True))
    return checks, _explain(taxes, presented, checks)


def _explain_charged(taxes: Taxes, presented: TaxReturn, difference: Decimal, notes: list[str]) -> None:
    """Un comprobante cuyo IVA es la diferencia: cancelado, timbrado después o con pago en otro mes."""

    def close(vat: Decimal) -> bool:
        return abs(vat - abs(difference)) <= 2 * TOLERANCE

    before = len(notes)
    if difference > 0:
        dates = {item.cfdi.uuid: day for item, day in taxes.cancelled}
        for uuid, items in _by_cfdi(item for item, _ in taxes.cancelled if item.kind != ISSUED_CREDIT).items():
            if close(_vat(items)):
                notes.append(f"IVA cobrado: los {difference:,.0f} declarados de más son el {items[0].cfdi.folio} de "
                             f"{items[0].cfdi.issuer_name} (IVA {_vat(items):,.2f}), cancelado el {dates[uuid]}.")
        for items in _by_cfdi(taxes.outside).values():
            if close(_vat(items)) and items[0].paid:
                notes.append(f"IVA cobrado: los {difference:,.0f} declarados de más son el complemento {items[0].cfdi.folio}, timbrado "
                             f"el {items[0].cfdi.issued:%d/%m/%Y} pero con fecha de pago {items[0].paid:%d/%m/%Y}: por fecha de pago "
                             f"corresponde a {month_label(diot._month_key(items[0].paid))}. Revise si la fecha está mal capturada.")
    else:
        presented_day = date.fromisoformat(presented.presented[:10])
        late = _by_cfdi(item for item in taxes.collected if item.cfdi.issued and item.cfdi.issued > presented_day)
        exact = [items for items in late.values() if close(_vat(items))]
        for items in exact:
            notes.append(f"IVA cobrado: los {-difference:,.0f} que faltan en lo declarado son el {items[0].cfdi.folio} "
                         f"(pago {items[0].paid:%d/%m/%Y}), timbrado el {items[0].cfdi.issued:%d/%m/%Y}, después de presentar.")
        if late and not exact:
            total = _vat(item for items in late.values() for item in items)
            notes.append(f"IVA cobrado: {len(late)} comprobante(s) con IVA de {total:,.2f} se timbraron después de presentar "
                         f"({', '.join(sorted(items[0].cfdi.folio for items in late.values())[:10])}). Lo declarado es "
                         f"{-difference:,.0f} menor que los XML vigentes.")
    if len(notes) == before:
        notes.append(f"IVA cobrado: {difference:,.0f} de diferencia sin un comprobante que la explique; revise la hoja «IVA cobrado».")


def _explain(taxes: Taxes, presented: TaxReturn, checks: list[Check]) -> list[str]:
    notes: list[str] = []
    by_concept = {check.concept: check for check in checks}

    charged = by_concept.get("IVA a cargo")
    if charged and charged.difference is not None and abs(charged.difference) > TOLERANCE:
        _explain_charged(taxes, presented, charged.difference, notes)
    counts = presented.counts.get("emitidas")
    own = [sum(1 for item in taxes.collected if item.kind == kind) for kind in (INVOICE, PAYMENT)]
    if counts and own != counts:
        notes.append(f"Emitidos: el SAT contó {counts[0]} factura(s) PUE y {counts[1]} documento(s) pagados; "
                     f"los XML vigentes son {own[0]} y {own[1]}.")

    credit = by_concept.get("IVA acreditable")
    if credit and credit.difference is not None and abs(credit.difference) > TOLERANCE:
        if credit.ledger is not None and abs(credit.ledger - credit.declared) <= TOLERANCE:
            notes.append(f"IVA acreditable: lo declarado es el saldo de contabilidad ({credit.ledger:,.2f}); la DIOT suma "
                         f"{credit.app:,.0f}. La hoja «Acreditable que difiere» trae las partidas.")
        else:
            notes.append(f"IVA acreditable: {credit.difference:,.0f} de diferencia contra la DIOT.")
        for entry in taxes.sheet.entries:
            if not entry.enters and entry.vat and abs(entry.vat - credit.difference) <= TOLERANCE:
                notes.append(f"IVA acreditable: la diferencia es igual al IVA de la factura {entry.cfdi.folio or entry.invoice} de "
                             f"{entry.cfdi.issuer_name}, que no entra en la DIOT.")
    for check in checks:
        if (not check.total and check.section == "IVA · pagado a proveedores" and check.difference is not None
                and abs(check.difference) > TOLERANCE and check.sat == check.declared):
            notes.append(f"{check.concept}: se declaró el prellenado del SAT ({check.sat:,.0f}), que suma las PUE por fecha de "
                         f"factura; lo pagado en el mes según la DIOT es {check.app:,.0f}.")
    for check in checks:
        if check.declared is None and check.app and check.total:
            notes.append(f"{check.section}: no hay declaración cargada con este concepto y la cédula tiene {check.app:,.0f}.")
    if not any(check.difference is not None and abs(check.difference) > TOLERANCE for check in checks if check.total):
        notes.append("Los totales declarados coinciden con la cédula.")
    return notes


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------

BOLD = Font(bold=True)
CAPTURE = PatternFill("solid", fgColor="FEF3C7")
BAD, GOOD = Font(color="B91C1C", bold=True), Font(color="15803D")


def _money(page, columns: range | list[int], dates: tuple[int, ...] = ()) -> None:
    for row in page.iter_rows(min_row=2):
        for index in columns:
            row[index].number_format = MONEY
        for index in dates:
            row[index].number_format = "dd/mm/yyyy"
    page.auto_filter.ref = page.dimensions


def _mark(cell, value: Decimal | None) -> None:
    if value is not None:
        cell.font = GOOD if abs(value) <= TOLERANCE else BAD


def write_excel(taxes: Taxes, output: Path | str, presented: TaxReturn | None = None) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()

    page = book.active
    page.title = "Para la declaración"
    diot._header(page, ["Impuesto", "Renglón", "Importe a capturar", "XML", "Visor SAT", "Contabilidad",
                        "Contabilidad o visor - XML", "Nota"], {1: 30, 2: 56, 3: 18, 4: 18, 5: 18, 6: 18, 7: 20, 8: 70})
    for line in taxes.lines:
        page.append([line.section, line.concept, line.amount, line.xml, line.view, line.ledger, line.difference, line.note])
        row = page[page.max_row]
        row[2].number_format = "#,##0"
        row[2].fill = CAPTURE
        for cell in row[3:7]:
            cell.number_format = "#,##0" if line.key == "trabajadores" else MONEY
        if line.total:
            for cell in row[:6]:
                cell.font = BOLD
        _mark(row[6], line.difference)
    page.auto_filter.ref = page.dimensions

    if presented is not None:
        checks, notes = compare(taxes, presented)
        page = book.create_sheet("Contra lo presentado")
        diot._header(page, ["Impuesto", "Renglón", "Prellenado SAT", "Declarado", "Cédula de la app", "Declarado - cédula",
                            "Contabilidad"], {1: 30, 2: 62, 3: 18, 4: 18, 5: 18, 6: 18, 7: 18})
        for check in checks:
            page.append([check.section, check.concept, check.sat, check.declared, check.app, check.difference, check.ledger])
            row = page[page.max_row]
            for cell in row[2:6]:
                cell.number_format = "#,##0"
            row[6].number_format = MONEY
            if check.total:
                for cell in row[:5]:
                    cell.font = BOLD
            _mark(row[5], check.difference)
        page.auto_filter.ref = page.dimensions
        page = book.create_sheet("Qué explica la diferencia")
        diot._header(page, ["Explicación"], {1: 160})
        for note in notes:
            page.append([note])
        page.append([f"Declaración {presented.kind.lower()}, operación {presented.operation}, presentada el "
                     f"{presented.presented[8:10]}/{presented.presented[5:7]}/{presented.presented[:4]} {presented.presented[11:]}."])

    if taxes.warnings:
        page = book.create_sheet("Avisos")
        diot._header(page, ["Aviso"], {1: 160})
        for text in taxes.warnings:
            page.append([text])

    page = book.create_sheet("IVA cobrado")
    diot._header(page, ["Estado", "Tipo", "Folio", "Cliente", "RFC", "Fecha del CFDI", "Fecha de pago", "Base 16%", "IVA 16%",
                        "Base 0%", "Exento", "No objeto", "IVA retenido", "Folio fiscal", "Factura pagada"],
                 {1: 26, 2: 20, 4: 40, 5: 15, 14: 38, 15: 38})
    for item, state in [(item, "Vigente") for item in taxes.collected] + [(item, f"Cancelado {day}".strip()) for item, day in taxes.cancelled]:
        amounts = item.amounts
        page.append([state, item.kind, item.cfdi.folio, item.cfdi.issuer_name, item.cfdi.issuer, item.cfdi.issued, item.paid,
                     *[amounts[name] for name in ("b16", "i16", "b0", "exe", "noobj", "ret_iva")], item.cfdi.uuid, item.invoice])
    _money(page, range(7, 13), (5, 6))

    page = book.create_sheet("Retenciones")
    diot._header(page, ["Tipo", "Proveedor", "RFC", "Folio", "Fecha", "Fecha de pago", "Base", "IVA 16%", "IVA retenido",
                        "ISR retenido", "Folio fiscal", "Motivo"], {1: 26, 2: 40, 3: 15, 11: 38, 12: 50})
    for item in sorted(taxes.withholdings, key=lambda item: (item.group, item.entry.cfdi.issuer_name)):
        entry = item.entry
        page.append([item.group, entry.cfdi.issuer_name, entry.cfdi.issuer, entry.cfdi.folio, entry.cfdi.issued, entry.paid,
                     item.base, entry.vat, entry.amounts["ret_iva"], entry.amounts["ret_isr"], entry.invoice, entry.reason])
    _money(page, range(6, 10), (4, 5))

    if taxes.mismatches:
        page = book.create_sheet("Acreditable que difiere")
        diot._header(page, ["Dónde está", "Fecha", "Póliza o folio", "Descripción o proveedor", "Efecto (contabilidad - DIOT)", "Detalle"],
                     {1: 22, 3: 24, 4: 50, 5: 18, 6: 110})
        for item in taxes.mismatches:
            page.append([item.side, item.day, item.reference, item.name, item.vat, item.detail])
        page.append(["TOTAL", None, None, None, sum((item.vat for item in taxes.mismatches), ZERO)])
        for cell in page[page.max_row]:
            cell.font = BOLD
        _money(page, [4], (1,))

    page = book.create_sheet("Nómina")
    diot._header(page, ["Fecha de pago", "RFC", "Percepciones", "Exento", "ISR neto", "Folio fiscal"], {2: 16, 3: 16, 6: 38})
    for item in sorted(taxes.receipts, key=lambda item: (item.paid, item.worker)):
        page.append([item.paid, item.worker, item.perceptions, item.exempt, item.isr, item.uuid])
    _money(page, range(2, 5), (0,))

    book.save(output)
    return output

"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/duplicates.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Posibles facturas duplicadas entre proveedores: dos proveedores distintos
    con facturas vigentes por lo mismo. Tres señales:

    1. Facturas con el mismo total, una contra una.
    2. Una factura cuyo total es la suma de varias de otro proveedor, emitidas
       o pagadas el mismo día.
    3. Un complemento cuyo pago, en el banco, salió a otro proveedor.

    Son coincidencias para revisar, no conclusiones: un precio fijo también
    repite importes. Por eso se informa si cada factura tiene su propio pago.
    Criterios en docs/facturas-duplicadas.md.
===============================================================================
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations
from pathlib import Path

from openpyxl import Workbook

from reports import diot
from reports.diot import ZERO, Cfdi, PaidRow
from reports.missing_xml import metadata_folder, saved_metadata
from reports.tax_sources import _day, _sheets, amount, plain

MAX_DAYS = 180
"""Más separadas que esto, dos facturas iguales ya no se relacionan."""
MIN_AMOUNT = Decimal("10000")
"""Importe desde el que una sola coincidencia con centavos, o un pago a otro proveedor, se informa."""
MIN_SUM = Decimal("50000")
"""Lo mismo para una factura en pesos cerrados o que iguala la suma de varias."""
MIN_REPEATED = 3
"""Importes distintos que deben repetirse para informar facturas menores."""
MIN_SHARE = Decimal("0.5")
"""Si los importes son pesos cerrados, qué parte de las facturas de un proveedor debe repetirse."""
TOLERANCE = Decimal("0.20")
HEADER_ROWS = 50
"""Renglones en que se busca el encabezado de la hoja del banco."""
BANK_DAYS = 5
"""Días de margen para buscar en el banco el pago al proveedor del complemento."""

SAME, SUM, BANK = "Mismo importe", "Suma de varias", "Pago a otro proveedor"
SEPARATE = "Mismo importe, cada una con su pago"
"""Suele ser un precio que se repite: queda en el Excel, sin aviso."""
ORDER = (BANK, SUM, SAME, SEPARATE)
COMPANY_WORDS = {"sa", "de", "cv", "s", "a", "c", "v", "rl", "sapi", "sc", "sas", "spr", "y", "la", "el", "los", "las", "del"}


@dataclass(slots=True)
class Transfer:
    """Una salida del banco con beneficiario."""

    day: date
    words: frozenset[str]
    amount: Decimal


@dataclass(slots=True)
class Finding:
    kind: str
    invoice: Cfdi
    """La factura (o el complemento) que hay que revisar."""
    others: list[Cfdi]
    """Facturas del otro proveedor; vacío si la señal es del banco."""
    other_rfc: str
    other_name: str
    total: Decimal
    vat: Decimal
    difference: Decimal = ZERO
    paid: date | None = None
    detail: str = ""

    @property
    def days(self) -> list[date]:
        found = [self.invoice.issued, self.paid, *(item.issued for item in self.others)]
        return [day for day in found if day]


@dataclass(slots=True)
class Result:
    rfc: str
    findings: list[Finding] = field(default_factory=list)
    xml_count: int = 0
    without_metadata: int = 0
    bank_rows: int | None = None
    """Transferencias leídas, o None si el Excel no tiene una hoja de banco."""
    notes: list[str] = field(default_factory=list)

    @property
    def alerts(self) -> list[tuple[str, list[Finding]]]:
        """Los grupos que ameritan aviso."""

        return [(kind, items) for kind, items in self.groups() if kind != SEPARATE]

    def groups(self) -> list[tuple[str, list[Finding]]]:
        """Por señal y pareja de proveedores, de mayor a menor importe."""

        found: dict[tuple, list[Finding]] = defaultdict(list)
        for item in self.findings:
            found[(item.kind, item.invoice.issuer, item.other_rfc)].append(item)
        return [
            (key[0], items) for key, items in sorted(
                found.items(), key=lambda pair: (ORDER.index(pair[0][0]), -sum(i.total for i in pair[1])))
        ]


def _vat(cfdi: Cfdi) -> Decimal:
    return cfdi.amounts["i16"] + cfdi.amounts["i8"]


# ----------------------------------------------------------------------
# Banco
# ----------------------------------------------------------------------


def name_words(name: str) -> frozenset[str]:
    """Palabras que distinguen a un proveedor, sin «SA de CV» ni artículos."""

    return frozenset(word for word in re.findall(r"[a-z0-9]+", plain(name)) if word not in COMPANY_WORDS)


def beneficiary(description: str) -> str:
    """Nombre del beneficiario en la descripción del banco; vacío si no lo trae."""

    text = str(description or "")
    found = re.search(r"SPEI\.\s*[^.]+\.\s*\d{10,18}\.\s*([^.]+)\.", text)
    if found:
        return found[1].strip()
    found = re.match(r"\s*([^():]+?)\s*\(BE\)", text)
    return found[1].strip() if found else ""


def read_bank(path: Path | str) -> list[Transfer] | None:
    """Salidas con beneficiario de las hojas con Fecha, Descripción y Cargo; None si no hay ninguna."""

    found: list[Transfer] | None = None
    for _, rows in _sheets(path):
        header: dict[str, int] = {}
        for index, row in enumerate(rows):
            if not header:
                if index >= HEADER_ROWS:
                    break
                cells = [plain(value) for value in row]
                if {"fecha", "descripcion", "cargo"} <= set(cells):
                    header = {name: cells.index(name) for name in ("fecha", "descripcion", "cargo")}
                    found = found or []
                continue
            day, paid = _day(row[header["fecha"]]), amount(row[header["cargo"]])
            words = name_words(beneficiary(row[header["descripcion"]]))
            if day and paid and paid > ZERO and words:
                found.append(Transfer(day, words, paid))
    return found


def _suppliers_paid(bank: list[Transfer], cfdis) -> list[tuple[Transfer, str]]:
    """Cada transferencia con el RFC de su beneficiario, solo si es inequívoco."""

    names = {item.issuer: name_words(item.issuer_name) for item in cfdis if item.issuer}
    known: dict[frozenset[str], str | None] = {}

    def find(words: frozenset[str]) -> str | None:
        exact = [rfc for rfc, own in names.items() if own == words]
        close = exact or [rfc for rfc, own in names.items() if own and (words <= own or own <= words)]
        return close[0] if len(close) == 1 else None

    result = []
    for item in bank:
        if item.words not in known:
            known[item.words] = find(item.words)
        if known[item.words]:
            result.append((item, known[item.words]))
    return result


def _paid_to_another(cfdis: dict[str, Cfdi], live: list[Cfdi], bank: list[Transfer]) -> list[Finding]:
    names = {item.issuer: item.issuer_name for item in cfdis.values()}
    by_day: dict[tuple[str, date], list[Decimal]] = defaultdict(list)
    for item, rfc in _suppliers_paid(bank, cfdis.values()):
        by_day[(rfc, item.day)].append(item.amount)
    payees: dict[date, set[str]] = defaultdict(set)
    for rfc, day in by_day:
        payees[day].add(rfc)

    def payee(issuer: str, paid: date, total: Decimal) -> tuple[str, int, Decimal] | None:
        """(RFC, transferencias, importe) si ese día el total salió a otro proveedor."""

        around = [paid + timedelta(days=shift) for shift in range(-BANK_DAYS, BANK_DAYS + 1)]
        if sum((sum(by_day.get((issuer, day), ())) for day in around), ZERO) >= total - TOLERANCE:
            return None  # el banco sí muestra el pago a este proveedor
        for other in sorted(payees[paid] - {issuer}):
            transfers = by_day[(other, paid)]
            if abs(sum(transfers, ZERO) - total) <= TOLERANCE:
                return other, len(transfers), sum(transfers, ZERO)
            single = next((value for value in transfers if abs(value - total) <= TOLERANCE), None)
            if single is not None:
                return other, 1, single
        return None

    # Un pago puede venir en varios complementos: se prueba cada uno y luego los del día juntos.
    paid_by: dict[tuple[str, date], dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for cfdi in live:
        if cfdi.kind == "P":
            for payment in cfdi.payments:
                paid_by[cfdi.issuer, payment.paid][cfdi.uuid].append(payment)

    found = []
    for (issuer, paid), complements in paid_by.items():
        totals = {uuid: sum((item.paid_amount for item in items), ZERO) for uuid, items in complements.items()}
        matches = {uuid: payee(issuer, paid, total) for uuid, total in totals.items() if total >= MIN_AMOUNT}
        rest = [uuid for uuid in totals if not matches.get(uuid)]
        together = sum((totals[uuid] for uuid in rest), ZERO)
        if len(rest) > 1 and together >= MIN_AMOUNT and (match := payee(issuer, paid, together)):
            matches.update(dict.fromkeys(rest, match))
        for uuid, match in matches.items():
            if not match:
                continue
            other, count, amount_paid = match
            vat = ZERO
            for item in complements[uuid]:
                if item.amounts is not None:
                    vat += item.amounts["i16"] + item.amounts["i8"]
                elif (invoice := cfdis.get(item.document)) and invoice.total:
                    vat += _vat(invoice) * item.paid_amount / invoice.total
            cfdi = cfdis[uuid]
            found.append(Finding(
                BANK, cfdi, [], other, names[other], totals[uuid], vat,
                totals[uuid] - amount_paid if uuid not in rest else together - amount_paid, paid,
                f"El {paid:%d/%m/%Y} el banco muestra {count} transferencia(s) a {names[other]} por {amount_paid:,.2f}, "
                f"y ninguna suficiente a {cfdi.issuer_name} en ±{BANK_DAYS} días."
                + (f" Es la suma de {len(rest)} complementos de ese día." if uuid in rest else ""),
            ))
    return found


# ----------------------------------------------------------------------
# Facturas
# ----------------------------------------------------------------------


def _near(first: Cfdi, second: Cfdi) -> bool:
    return abs((first.issued - second.issued).days) <= MAX_DAYS


def _whole(value: Decimal) -> bool:
    return value == value.to_integral_value()


def _paid_apart(first: Cfdi, second: Cfdi, control: dict[str, PaidRow]) -> bool:
    days = {control[item.uuid].paid if item.uuid in control else None for item in (first, second)}
    return None not in days and len(days) == 2


def _payment_detail(first: Cfdi, second: Cfdi, control: dict[str, PaidRow]) -> str:
    """Si el control de pagos muestra un pago para cada factura."""

    if not control:
        return "Sin control de pagos para comprobar."
    days = [control[item.uuid].paid if item.uuid in control else None for item in (first, second)]
    if all(days):
        if days[0] == days[1]:
            return f"Las dos aparecen pagadas el {days[0]:%d/%m/%Y}."
        return f"Cada una tiene su pago ({days[0]:%d/%m/%Y} y {days[1]:%d/%m/%Y}): puede ser un precio que se repite."
    if any(days):
        paid, other = (first, second) if days[0] else (second, first)
        return f"Solo hay pago de {paid.issuer_name} ({(days[0] or days[1]):%d/%m/%Y}); {other.issuer_name} no tiene."
    return "Ninguna tiene pago en el control."


def _same_amount(invoices: list[Cfdi], control: dict[str, PaidRow]) -> list[Finding]:
    by_total: dict[Decimal, dict[str, list[Cfdi]]] = defaultdict(lambda: defaultdict(list))
    issued: dict[str, list[date]] = defaultdict(list)
    for item in invoices:
        issued[item.issuer].append(item.issued)
        by_total[item.total][item.issuer].append(item)
    pairs: dict[tuple[str, str], list[tuple[Cfdi, Cfdi]]] = defaultdict(list)
    for suppliers in by_total.values():
        for one, two in combinations(sorted(suppliers), 2):
            # Una contra una, la más cercana en fecha, sin usar dos veces la misma.
            candidates = sorted(
                ((abs((a.issued - b.issued).days), a.issued, b.issued, a.uuid, b.uuid, a, b)
                 for a in suppliers[one] for b in suppliers[two] if _near(a, b)), key=lambda item: item[:5])
            used: set[str] = set()
            for *_, first, second in candidates:
                if first.uuid not in used and second.uuid not in used:
                    used |= {first.uuid, second.uuid}
                    pairs[one, two].append((first, second))

    found = []
    for suppliers, matches in pairs.items():
        totals = {first.total for first, _ in matches}
        days = [item.issued for pair in matches for item in pair]
        # Solo las facturas de los meses en que coinciden: un proveedor de años no diluye la señal.
        fewest = min(sum(min(days) <= day <= max(days) for day in issued[rfc]) for rfc in suppliers)
        repeated = (
            len(totals) >= MIN_REPEATED
            and sum((first.total for first, _ in matches), ZERO) >= MIN_AMOUNT
            and (sum(not _whole(total) for total in totals) >= MIN_REPEATED or len(matches) >= fewest * MIN_SHARE)
        )
        for pair in matches:
            if not repeated and pair[0].total < (MIN_SUM if _whole(pair[0].total) else MIN_AMOUNT):
                continue
            early, late = sorted(pair, key=lambda item: (item.issued, item.uuid))
            found.append(Finding(
                SEPARATE if _paid_apart(early, late, control) else SAME, late, [early], early.issuer, early.issuer_name, late.total, _vat(late),
                paid=control[late.uuid].paid if late.uuid in control else None,
                detail=_payment_detail(early, late, control),
            ))
    # La pareja se informa siempre en el mismo sentido: revisar al que facturó después la mayoría.
    return _one_direction(found, control)


def _one_direction(found: list[Finding], control: dict[str, PaidRow]) -> list[Finding]:
    later: dict[frozenset[str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for item in found:
        later[frozenset((item.invoice.issuer, item.other_rfc))][item.invoice.issuer] += 1
    result = []
    for item in found:
        votes = later[frozenset((item.invoice.issuer, item.other_rfc))]
        if item.invoice.issuer != min(votes, key=lambda rfc: (-votes[rfc], rfc)):
            other = item.others[0]
            item = Finding(
                item.kind, other, [item.invoice], item.invoice.issuer, item.invoice.issuer_name, other.total, _vat(other),
                paid=control[other.uuid].paid if other.uuid in control else None, detail=item.detail,
            )
        result.append(item)
    return result


def _sums(invoices: list[Cfdi], control: dict[str, PaidRow], complements: dict[str, date]) -> list[Finding]:
    """Una factura contra el grupo más cercano a su pago; un mismo importe puede repetirse cada mes."""

    groups: dict[frozenset[str], tuple[list[Cfdi], date, str]] = {}
    for name, key in (
        ("pagadas", lambda item: control[item.uuid].paid if item.uuid in control else None),
        ("emitidas", lambda item: item.issued),
    ):
        by_day: dict[tuple[str, date], list[Cfdi]] = defaultdict(list)
        for item in invoices:
            if day := key(item):
                by_day[item.issuer, day].append(item)
        for (_, day), items in by_day.items():
            if len(items) > 1:
                groups.setdefault(frozenset(item.uuid for item in items), (items, day, f"{name} el {day:%d/%m/%Y}"))
    sums = [(sum((item.total for item in items), ZERO), *rest) for items, *rest in ((g[0], *g) for g in groups.values())]
    sums = sorted((item for item in sums if item[0] >= MIN_SUM), key=lambda item: item[0])
    totals = [item[0] for item in sums]

    found = []
    for invoice in invoices:
        if invoice.total < MIN_SUM:
            continue
        paid = complements.get(invoice.uuid) or (control[invoice.uuid].paid if invoice.uuid in control else None)
        close = [
            (abs((day - (paid or invoice.issued)).days), items[0].issuer, total, items, text) for total, items, day, text in
            sums[bisect_left(totals, invoice.total - TOLERANCE):bisect_right(totals, invoice.total + TOLERANCE)]
            if items[0].issuer != invoice.issuer and all(_near(invoice, item) for item in items)
        ]
        if close:
            _, _, total, items, text = min(close, key=lambda item: item[:2])
            found.append(Finding(
                SUM, invoice, sorted(items, key=lambda item: item.folio), items[0].issuer, items[0].issuer_name,
                invoice.total, _vat(invoice), invoice.total - total,
                paid,
                f"Es la suma de {len(items)} facturas de {items[0].issuer_name} {text}.",
            ))
    return found


# ----------------------------------------------------------------------
# Revisión
# ----------------------------------------------------------------------


def find(
    cfdis: dict[str, Cfdi],
    statuses: dict[str, str] | None = None,
    control: dict[str, PaidRow] | None = None,
    bank: list[Transfer] | None = None,
) -> list[Finding]:
    """Coincidencias entre proveedores de los CFDI vigentes, de cualquier fecha."""

    statuses, control = statuses or {}, control or {}
    live = [item for item in cfdis.values() if str(statuses.get(item.uuid, "1")).strip() != "0"]
    invoices = [item for item in live if item.kind == "I" and item.total > ZERO and item.issued and item.issuer]
    complements: dict[str, date] = {}
    for item in live:
        for payment in item.payments:
            complements[payment.document] = min(payment.paid, complements.get(payment.document, payment.paid))
    return _same_amount(invoices, control) + _sums(invoices, control, complements) + (_paid_to_another(cfdis, live, bank) if bank else [])


def check(base: Path | str, rfc: str, start: date, end: date, payments_file: Path | str | None = None) -> Result:
    """Coincidencias donde alguna factura o pago cae en el periodo."""

    base, rfc = Path(base), rfc.upper()
    cfdis, count = diot.collect(base / "Recibidos" / rfc, rfc)
    _, metadata = saved_metadata(metadata_folder(base, "Recibidos", rfc))
    statuses = {uuid: str(row.get("Estatus", "")).strip() for uuid, row in metadata.items()}
    control = bank = None
    result = Result(rfc, xml_count=count)
    if payments_file:
        control = diot.read_payment_control(Path(payments_file))
        bank = read_bank(payments_file)
        result.bank_rows = None if bank is None else len(bank)
    if control is None:
        result.notes.append("Sin control de pagos: no se puede decir si cada factura tiene su propio pago.")
    if bank is None:
        result.notes.append("Sin hoja de banco (Fecha, Descripción, Cargo): no se comprobó a quién salió cada pago.")
    result.findings = [
        item for item in find(cfdis, statuses, control, bank) if any(start <= day <= end for day in item.days)
    ]
    used = {cfdi.uuid for item in result.findings for cfdi in (item.invoice, *item.others)}
    result.without_metadata = len(used - statuses.keys())
    if result.without_metadata:
        result.notes.append(
            f"{result.without_metadata} de los CFDI señalados no están en la metadata: se tomaron como vigentes; "
            "compruebe su estatus."
        )
    return result


def group_text(kind: str, items: list[Finding]) -> str:
    """Un grupo en una frase."""

    first, total = items[0], sum((item.total for item in items), ZERO)
    vat = sum((item.vat for item in items), ZERO)
    name, other = first.invoice.issuer_name, first.other_name
    amounts = f"por {total:,.2f} (IVA {vat:,.2f})"
    if kind == BANK:
        return f"{len(items)} pago(s) de complementos de {name} {amounts} salieron del banco a {other}."
    if kind == SUM:
        return f"{len(items)} coincidencia(s) {amounts}: facturas de {name} que igualan la suma de varias de {other}."
    return f"{len(items)} factura(s) de {name} {amounts} con el mismo importe que otras vigentes de {other}."


def worksheet_warnings(sheet, findings: list[Finding]) -> list[str]:
    """Avisos para la DIOT: grupos que tocan lo que está en el papel de trabajo del mes."""

    mine = {uuid for entry in sheet.entries if entry.enters is not False for uuid in (entry.invoice, entry.cfdi.uuid)}
    result = Result(sheet.rfc, [
        item for item in findings if mine & {
            item.invoice.uuid, *(other.uuid for other in item.others), *(payment.document for payment in item.invoice.payments)}
    ])
    return [group_text(kind, items) for kind, items in result.alerts]


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------


def write_excel(result: Result, start: date, end: date, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    money = "#,##0.00"

    sheet = book.active
    sheet.title = "Resumen"
    diot._header(sheet, ["Señal", "Proveedor a revisar", "RFC", "Otro proveedor", "RFC otro", "Casos", "Total", "IVA"],
                 {1: 24, 2: 42, 3: 16, 4: 42, 5: 16, 6: 9, 7: 18, 8: 16})
    for kind, items in result.groups():
        first = items[0]
        sheet.append([kind, first.invoice.issuer_name, first.invoice.issuer, first.other_name, first.other_rfc, len(items),
                      sum((i.total for i in items), ZERO), sum((i.vat for i in items), ZERO)])
        sheet.cell(sheet.max_row, 7).number_format = sheet.cell(sheet.max_row, 8).number_format = money
    last = sheet.max_row
    sheet.auto_filter.ref = f"A1:H{last}"
    for text in (
        "", f"Periodo: {start:%d/%m/%Y} al {end:%d/%m/%Y}. {result.xml_count:,} XML recibidos leídos.",
        "Son coincidencias para revisar, no conclusiones. Un precio fijo también repite importes.",
        "Una misma operación puede aparecer en más de una señal: no sume los renglones entre sí.", *result.notes,
    ):
        sheet.append([text])

    detail = book.create_sheet("Detalle")
    columns = ["Señal", "Proveedor a revisar", "RFC", "Tipo", "Folio", "Fecha", "Folio fiscal", "Fecha de pago", "Total", "IVA",
               "Otro proveedor", "RFC otro", "Facturas del otro", "Fechas del otro", "Folios fiscales del otro", "Diferencia", "Qué se encontró"]
    diot._header(detail, columns, dict(enumerate(
        (22, 34, 16, 14, 12, 12, 39, 13, 16, 14, 34, 16, 26, 24, 42, 11, 90), start=1)))
    for kind, items in result.groups():
        for item in sorted(items, key=lambda i: (i.paid or i.invoice.issued or date.min, i.invoice.folio)):
            cfdi = item.invoice
            days = sorted({other.issued for other in item.others})
            detail.append([
                kind, cfdi.issuer_name, cfdi.issuer, "Complemento" if cfdi.kind == "P" else f"Factura {cfdi.method}".strip(),
                cfdi.folio, cfdi.issued, cfdi.uuid, item.paid, item.total, item.vat, item.other_name, item.other_rfc,
                ", ".join(other.folio or "s/f" for other in item.others), ", ".join(f"{day:%d/%m/%Y}" for day in days),
                ", ".join(other.uuid for other in item.others), item.difference, item.detail,
            ])
            row = detail.max_row
            for column in (6, 8):
                detail.cell(row, column).number_format = "dd/mm/yyyy"
            for column in (9, 10, 16):
                detail.cell(row, column).number_format = money
    detail.auto_filter.ref = detail.dimensions
    book.save(output)
    book.close()
    return output

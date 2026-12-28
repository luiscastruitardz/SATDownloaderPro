"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/diot_visor.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Comparativa de la DIOT del mes contra el visor de CFDI del SAT.

    El visor suma las facturas PUE por su fecha y los complementos por su
    fecha de pago; la DIOT lleva lo pagado en el mes. Por eso se comparan
    tres cifras: visor, XML descargados (con el criterio del visor) y DIOT.

    - Visor contra XML: si falta o sobra algún CFDI. El visor solo trae
      totales, así que esta diferencia no se puede abrir por factura.
    - XML contra DIOT: se explica factura por factura.

    Los datos del visor salen de la hoja «Visor I» del Excel de Bancos, en
    cualquiera de sus dos acomodos: tablas con «Naturaleza: Recibidos» y
    «Tipo: PUE» o «PAGO», o tablas con el título «Suma de facturas vigentes
    recibidas tipo ingreso pue» y «… comp pago».
===============================================================================
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from reports import diot
from reports.diot import CREDIT, MONEY, MONTHS, NO_COMPLEMENT, PPD, PUE, ZERO, Worksheet

TITLES = {
    PUE: "facturas vigentes recibidas tipo ingreso pue",
    PPD: "facturas vigentes recibidas tipo ingreso comp pago",
}
TYPES = {"pue": PUE, "pago": PPD}
"""«Tipo:» de las tablas de recibidos -> cuál es. «Todos» y «PPD» no se comparan."""
CONCEPTS = {
    "count": "CFDI vigentes", "noobj": "No objeto", "exe": "Exento", "b0": "Base tasa 0%",
    "b8": "Base 8%", "b16": "Base 16%", "i8": "IVA 8%", "i16": "IVA 16%",
    "ret_isr": "ISR retenido", "ret_iva": "IVA retenido",
}
AMOUNTS = tuple(name for name in CONCEPTS if name != "count")
BASES = ("noobj", "exe", "b0", "b8", "b16")
TOLERANCE = Decimal("1")  # el visor viene en pesos cerrados


@dataclass(slots=True)
class Visor:
    sheet: str
    pue: dict[str, Decimal]
    payments: dict[str, Decimal]


@dataclass(slots=True)
class Line:
    """Un concepto: lo que dice el visor, lo que suman los XML y lo que va en la DIOT."""

    group: str
    concept: str
    visor: Decimal
    xml: Decimal
    diot: Decimal | None
    """None si no aplica (el número de CFDI no es comparable)."""


@dataclass(slots=True)
class Difference:
    """Una factura que hace distinta la DIOT de los XML del mes."""

    cause: str
    supplier: str
    rfc: str
    invoice: str
    issued: date | None
    paid: date | None
    value: Decimal
    vat: Decimal
    detail: str


@dataclass(slots=True)
class Comparison:
    rfc: str
    month: str
    visor_file: str
    visor_sheet: str
    lines: list[Line] = field(default_factory=list)
    bridge: list[tuple[str, int | None, Decimal, Decimal]] = field(default_factory=list)
    """Del visor a la DIOT: (concepto, facturas, valor, IVA)."""
    differences: list[Difference] = field(default_factory=list)
    sources: list[diot.SourceLine] = field(default_factory=list)


# ----------------------------------------------------------------------
# Visor
# ----------------------------------------------------------------------


def _columns(cells: list) -> dict[str, int]:
    """Encabezado de la tabla -> columna. 0.08 y 0.16 salen dos veces: base e impuesto."""

    names = {"vigentes": "count", "isr": "ret_isr", "iva": "ret_iva", "no objeto": "noobj", "exento": "exe"}
    found: dict[str, int] = {}
    for index, cell in enumerate(cells):
        if cell is None or cell == "":
            continue
        text = str(cell).strip().lower()
        if text in names:
            found.setdefault(names[text], index)
            continue
        try:
            rate = float(text.rstrip("%"))
        except ValueError:
            continue
        rate = rate / 100 if rate >= 1 else rate
        if rate == 0:
            found.setdefault("b0", index)
        elif rate in (0.08, 0.16):
            digits = "8" if rate == 0.08 else "16"
            found.setdefault(f"i{digits}" if f"b{digits}" in found else f"b{digits}", index)
    return found


def _beside(row) -> str:
    """Lo escrito a la derecha de «Naturaleza:» o «Tipo:»."""

    return next((str(cell).strip().lower() for cell in row[1:] if cell not in (None, "")), "")


def read_visor(path: Path | str, month: str) -> Visor | None:
    """Renglones del mes de las dos tablas del visor; None si el libro no las tiene."""

    path = Path(path)
    year, number = (int(part) for part in month.split("-"))
    # Las tablas no dicen el año; si el nombre del archivo lo trae, tiene que ser el mismo.
    years = {int(value) for value in re.findall(r"(?<!\d)20\d\d(?!\d)", path.stem)}
    if years and year not in years:
        raise ValueError(f"{path.name} parece ser de {min(years)} y la DIOT es de {year}.")

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in sorted(book.worksheets, key=lambda item: "visor" not in item.title.lower()):
            found: dict[str, dict[str, Decimal]] = {}
            current, header, received = None, None, False
            for row in sheet.iter_rows(max_row=300, values_only=True):
                first = " ".join(str(row[0]).lower().split()) if row and row[0] is not None else ""
                title = next((kind for kind, text in TITLES.items() if first.endswith(text)), None)
                if title:
                    current, header = title, None
                elif first.startswith("suma de"):
                    current = None
                elif first.startswith("natural"):
                    current, received = None, _beside(row).startswith("recibid")
                elif first.rstrip(" :") == "tipo":
                    current, header = TYPES.get(_beside(row)) if received else None, None
                elif current and first == "periodo":
                    header = _columns(list(row))
                    if not {"count", "b16", "i16"} <= set(header):
                        raise ValueError(f"La tabla del visor en «{sheet.title}» no tiene las columnas esperadas.")
                elif current and header and first == MONTHS[number - 1]:
                    found[current] = {
                        name: diot._dec(row[header[name]]) if name in header and header[name] < len(row) else ZERO
                        for name in CONCEPTS
                    }
            if len(found) == len(TITLES):
                return Visor(sheet.title, found[PUE], found[PPD])
            if found:
                raise ValueError(f"En «{sheet.title}» falta la tabla del visor de facturas PUE o la de complementos.")
        return None
    finally:
        book.close()


# ----------------------------------------------------------------------
# Comparativa
# ----------------------------------------------------------------------


def _value(amounts) -> Decimal:
    return sum((amounts[name] for name in BASES), ZERO)


def _vat(amounts) -> Decimal:
    return amounts["i16"] + amounts["i8"]


def _sum(items) -> dict[str, Decimal]:
    totals = {name: ZERO for name in AMOUNTS}
    for amounts in items:
        for name in AMOUNTS:
            totals[name] += amounts[name]
    return totals


BY_RULE = "IMSS e Infonavit: no entran en la DIOT"
OTHER_MONTH = "PUE del mes que no entra: no tiene pago en este mes"
MARKED_NO = "PUE del mes marcada «No entra»"
PUE_PENDING = "PUE del mes por validar"
PUE_EARLIER = "PUE de otro mes pagada en este"
COMPLEMENT_OUT = "Complemento del mes que no entra"
COMPLEMENT_PENDING = "Complemento del mes por validar"
PPD_OTHER = "PPD que entra sin complemento con pago en este mes"
PPD_MISSING = "PPD pagada sin complemento"
DIFFERENT = "Mismo CFDI con importe distinto"
CREDITS = "Notas de crédito (el visor de ingresos no las resta)"
CAUSES = (BY_RULE, OTHER_MONTH, MARKED_NO, PUE_PENDING, PUE_EARLIER, COMPLEMENT_OUT, COMPLEMENT_PENDING,
          PPD_OTHER, PPD_MISSING, DIFFERENT, CREDITS)


def _cause(kind: str, in_xml: bool, entries: list[diot.Entry]) -> str:
    included = [entry for entry in entries if entry.enters]
    pending = any(entry.enters is None for entry in entries)
    if kind == CREDIT:
        return CREDITS
    if in_xml and included:
        return DIFFERENT
    if in_xml and entries and entries[0].cfdi.issuer in diot.EXCLUDED:
        return BY_RULE
    if kind == PUE:
        if not in_xml:
            return PUE_EARLIER
        return PUE_PENDING if pending else MARKED_NO if entries else OTHER_MONTH
    if in_xml:
        return COMPLEMENT_PENDING if pending else COMPLEMENT_OUT
    return PPD_MISSING if any(entry.kind == NO_COMPLEMENT for entry in included) else PPD_OTHER


def compare(sheet: Worksheet, visor: Visor, visor_file: Path | str = "") -> Comparison:
    result = Comparison(sheet.rfc, sheet.month, Path(visor_file).name, visor.sheet, sources=sheet.sources)
    included = sheet.included
    blocks = (
        ("Facturas PUE", visor.pue, PUE, (PUE,)),
        ("Complementos de pago (PPD)", visor.payments, PPD, (PPD, NO_COMPLEMENT)),
    )
    xml_all = []
    for group, seen, kind, kinds in blocks:
        lines = [line for line in sheet.sources if line.kind == kind]
        xml = _sum(line.amounts for line in lines)
        declared = _sum(entry.amounts for entry in included if entry.kind in kinds)
        count = Decimal(len({line.cfdi.uuid for line in lines}))
        result.lines.append(Line(group, CONCEPTS["count"], seen["count"], count, None))
        for name in AMOUNTS:
            if seen[name] or xml[name] or declared[name]:
                result.lines.append(Line(group, CONCEPTS[name], seen[name], xml[name], declared[name]))
        xml_all.append(xml)
    seen, xml = _sum((visor.pue, visor.payments)), _sum(xml_all)
    credit = [entry for entry in included if entry.kind == CREDIT]
    if credit:
        result.lines.append(Line("Notas de crédito", "Valor sin IVA", ZERO, ZERO, sum((entry.value for entry in credit), ZERO)))
        result.lines.append(Line("Notas de crédito", "IVA", ZERO, ZERO, sum((entry.vat for entry in credit), ZERO)))
    final_value = sum((entry.value for entry in included), ZERO)
    final_vat = sum((entry.vat for entry in included), ZERO)
    result.lines.append(Line("Total", "Valor sin IVA", _value(seen), _value(xml), final_value))
    result.lines.append(Line("Total", "IVA", _vat(seen), _vat(xml), final_vat))

    # XML contra DIOT, factura por factura.
    groups: dict[tuple[str, str], tuple[list, list]] = defaultdict(lambda: ([], []))
    for line in sheet.sources:
        groups[(line.kind, line.invoice)][0].append(line)
    for entry in sheet.entries:
        if entry.kind != CREDIT:
            groups[(PUE if entry.kind == PUE else PPD, entry.invoice)][1].append(entry)
    for entry in credit:
        groups[(CREDIT, entry.cfdi.uuid)][1].append(entry)
    for (kind, invoice), (lines, entries) in groups.items():
        entering = [entry for entry in entries if entry.enters]
        value = sum((entry.value for entry in entering), ZERO) - sum((_value(line.amounts) for line in lines), ZERO)
        vat = sum((entry.vat for entry in entering), ZERO) - sum((_vat(line.amounts) for line in lines), ZERO)
        if not value and not vat:
            continue
        cfdi = (entries[0] if entries else lines[0]).cfdi
        detail = " ".join(dict.fromkeys(text for entry in entries for text in (entry.note, entry.reason) if text))
        result.differences.append(Difference(
            cause=_cause(kind, bool(lines), entries), supplier=cfdi.issuer_name, rfc=cfdi.issuer, invoice=invoice,
            issued=cfdi.issued, paid=next((item.paid for item in (*entries, *lines) if item.paid), None),
            value=value, vat=vat, detail=detail,
        ))
    result.differences.sort(key=lambda item: (CAUSES.index(item.cause), -abs(item.vat), -abs(item.value)))

    result.bridge.append(("Visor del SAT (PUE + complementos)", None, _value(seen), _vat(seen)))
    result.bridge.append(("CFDI distintos entre el visor y los XML descargados", None,
                          _value(xml) - _value(seen), _vat(xml) - _vat(seen)))
    result.bridge.append(("XML descargados, con el criterio del visor", None, _value(xml), _vat(xml)))
    for cause in CAUSES:
        items = [item for item in result.differences if item.cause == cause]
        if items:
            result.bridge.append((cause, len(items), sum((item.value for item in items), ZERO),
                                  sum((item.vat for item in items), ZERO)))
    result.bridge.append(("DIOT del mes", len(included), final_value, final_vat))
    return result


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------

TOTAL_ROWS = ("Visor del SAT", "XML descargados, con", "DIOT del mes")


def write_excel(comparison: Comparison, output: Path | str) -> Path:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    bold = Font(bold=True)

    page = book.active
    page.title = "Comparativa"
    diot._header(page, ["Grupo", "Concepto", "Visor", "XML descargados", "XML - Visor", "DIOT", "DIOT - Visor"],
                 {1: 30, 2: 22, 3: 18, 4: 18, 5: 18, 6: 18, 7: 18})
    for line in comparison.lines:
        row = page.max_row + 1
        counted = line.diot is None
        page.append([line.group, line.concept, line.visor, line.xml, f"=D{row}-C{row}",
                     None if counted else line.diot, None if counted else f"=F{row}-C{row}"])
        for cell in page[row][2:]:
            cell.number_format = "#,##0" if counted else MONEY
        if line.group == "Total":
            for cell in page[row]:
                cell.font = bold

    bridge = book.create_sheet("Del visor a la DIOT")
    diot._header(bridge, ["Concepto", "Facturas", "Valor sin IVA", "IVA"], {1: 62, 2: 12, 3: 18, 4: 18})
    for concept, count, value, vat in comparison.bridge:
        bridge.append([concept, count, value, vat])
        for cell in bridge[bridge.max_row][2:]:
            cell.number_format = MONEY
        if concept.startswith(TOTAL_ROWS):
            for cell in bridge[bridge.max_row]:
                cell.font = bold

    detail = book.create_sheet("Facturas que difieren")
    diot._header(detail, ["Causa", "Proveedor", "RFC", "Folio factura", "Fecha", "Fecha de pago", "Valor sin IVA",
                          "IVA", "Motivo y antecedente"], {1: 52, 2: 34, 3: 15, 4: 38, 7: 16, 8: 16, 9: 70})
    for item in comparison.differences:
        detail.append([item.cause, item.supplier, item.rfc, item.invoice, item.issued, item.paid, item.value, item.vat, item.detail])
    for row in detail.iter_rows(min_row=2):
        row[4].number_format = row[5].number_format = "dd/mm/yyyy"
        row[6].number_format = row[7].number_format = MONEY
    detail.auto_filter.ref = detail.dimensions

    # Para buscar en el portal lo que el visor no trae (o trae de más).
    source = book.create_sheet("XML del mes")
    diot._header(source, ["Grupo", "Proveedor", "RFC", "Folio CFDI", "Folio factura", "Fecha", "Fecha de pago",
                          *[CONCEPTS[name] for name in AMOUNTS]], {2: 34, 3: 15, 4: 38, 5: 38})
    for line in sorted(comparison.sources, key=lambda item: (item.kind != PUE, item.cfdi.issuer_name, item.cfdi.issued or date.min)):
        source.append(["PUE" if line.kind == PUE else "Complemento", line.cfdi.issuer_name, line.cfdi.issuer, line.cfdi.uuid,
                       line.invoice, line.cfdi.issued, line.paid, *[line.amounts[name] for name in AMOUNTS]])
    for row in source.iter_rows(min_row=2):
        row[5].number_format = row[6].number_format = "dd/mm/yyyy"
        for cell in row[7:]:
            cell.number_format = MONEY
    source.auto_filter.ref = source.dimensions

    book.save(output)
    return output

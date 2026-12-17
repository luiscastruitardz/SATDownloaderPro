"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/diot.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    DIOT (Declaración Informativa de Operaciones con Terceros) a partir de
    los XML recibidos. Un renglón por proveedor y tipo de operación con los
    54 campos de la carga batch del SAT, más el archivo de texto listo
    para subir (campos separados por «|»).

    Qué entra en cada mes (actos pagados):
    - Facturas de ingreso PUE, por su fecha.
    - Facturas PPD, por los complementos de pago recibidos con fecha de
      pago en el mes (lo pagado de cada factura).
    - Notas de crédito (egreso), por su fecha, como devoluciones.
    - Si se indica una cédula de impuestos con la hoja «MM Recibidas»
      (columnas UUID, ¿Entra? e «IVA del mes»), en ese mes mandan las
      facturas marcadas «Sí» y su proporción pagada; los XML dan el
      desglose. Así el IVA de la DIOT cuadra con el de la cédula.

    Tipo de operación: «Servicios profesionales» (03) si la factura retiene
    ISR, «Uso o goce temporal de bienes» (06) si además es arrendamiento
    (régimen 606 o clave 8013xxxx), «Otros» (85) en lo demás.
    Los canceles salen de la metadata guardada (Estatus 0).
===============================================================================
"""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from lxml import etree
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from reports.missing_xml import saved_metadata

ZERO = Decimal("0")
ONE = Decimal("1")
FOREIGN_RFC = "XEXX010101000"
GLOBAL_RFC = "XAXX010101000"
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")

THIRD_PARTY = {"04": "Proveedor nacional", "05": "Proveedor extranjero", "15": "Proveedor global"}
OPERATION = {
    "02": "Enajenación de bienes", "03": "Prestación de servicios profesionales",
    "06": "Uso o goce temporal de bienes", "85": "Otros", "87": "Operaciones globales",
}

# Los 54 campos de la carga batch, en orden.
FIELDS = (
    "Tipo de tercero",
    "Tipo de operación",
    "RFC",
    "Número de identificación fiscal",
    "Nombre del extranjero",
    "País o jurisdicción de residencia fiscal",
    "Especificar lugar de jurisdicción fiscal",
    "Valor pagado · región fronteriza norte",
    "Devoluciones · región fronteriza norte",
    "Valor pagado · región fronteriza sur",
    "Devoluciones · región fronteriza sur",
    "Valor pagado · tasa 16%",
    "Devoluciones · tasa 16%",
    "Valor pagado · importación bienes tangibles 16%",
    "Devoluciones · importación bienes tangibles 16%",
    "Valor pagado · importación intangibles y servicios 16%",
    "Devoluciones · importación intangibles y servicios 16%",
    "IVA exclusivamente gravadas · frontera norte",
    "IVA con proporción · frontera norte",
    "IVA exclusivamente gravadas · frontera sur",
    "IVA con proporción · frontera sur",
    "IVA exclusivamente gravadas · tasa 16%",
    "IVA con proporción · tasa 16%",
    "IVA exclusivamente gravadas · importación tangibles",
    "IVA con proporción · importación tangibles",
    "IVA exclusivamente gravadas · importación intangibles",
    "IVA con proporción · importación intangibles",
    "IVA no acreditable proporción · frontera norte",
    "IVA no acreditable requisitos · frontera norte",
    "IVA no acreditable exentas · frontera norte",
    "IVA no acreditable no objeto · frontera norte",
    "IVA no acreditable proporción · frontera sur",
    "IVA no acreditable requisitos · frontera sur",
    "IVA no acreditable exentas · frontera sur",
    "IVA no acreditable no objeto · frontera sur",
    "IVA no acreditable proporción · tasa 16%",
    "IVA no acreditable requisitos · tasa 16%",
    "IVA no acreditable exentas · tasa 16%",
    "IVA no acreditable no objeto · tasa 16%",
    "IVA no acreditable proporción · importación tangibles",
    "IVA no acreditable requisitos · importación tangibles",
    "IVA no acreditable exentas · importación tangibles",
    "IVA no acreditable no objeto · importación tangibles",
    "IVA no acreditable proporción · importación intangibles",
    "IVA no acreditable requisitos · importación intangibles",
    "IVA no acreditable exentas · importación intangibles",
    "IVA no acreditable no objeto · importación intangibles",
    "IVA retenido por el contribuyente",
    "Importación exenta",
    "Actos pagados exentos",
    "Actos pagados a la tasa 0%",
    "No objeto en territorio nacional",
    "No objeto sin establecimiento en territorio nacional",
    "Manifiesto efectos fiscales",
)

# Importe del desglose -> campo de la DIOT (número de campo, 1 a 54).
AMOUNT_FIELD = {
    "b8": 8, "dev8": 9, "b16": 12, "dev16": 13, "i8": 18, "i16": 22,
    "ret_iva": 48, "exe": 50, "b0": 51, "noobj": 52,
}
AMOUNTS = ("b16", "i16", "b8", "i8", "b0", "exe", "noobj", "ret_iva", "ret_isr", "dev16", "dev8")
AMOUNT_NAMES = {
    "b16": "Valor 16%", "i16": "IVA 16%", "b8": "Valor 8%", "i8": "IVA 8%", "b0": "Valor 0%",
    "exe": "Exento", "noobj": "No objeto", "ret_iva": "IVA retenido", "ret_isr": "ISR retenido",
    "dev16": "Devoluciones 16%", "dev8": "Devoluciones 8%",
}

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
MIN_XML_BYTES = 600  # DM4 deja archivos .xml de ~300 bytes que no son CFDI


# ----------------------------------------------------------------------
# Lectura de XML
# ----------------------------------------------------------------------


def _local(element) -> str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def _children(element, name: str) -> list:
    return [] if element is None else [child for child in element if _local(child) == name]


def _child(element, name: str):
    found = _children(element, name)
    return found[0] if found else None


def _dec(value) -> Decimal:
    try:
        return Decimal(str(value).strip()) if value not in (None, "") else ZERO
    except InvalidOperation:
        return ZERO


def _date(value: str) -> date | None:
    try:
        return datetime.fromisoformat(value.strip()[:19]).date()
    except (AttributeError, ValueError):
        return None


def _empty() -> dict[str, Decimal]:
    return {name: ZERO for name in AMOUNTS}


def _rate_key(rate: Decimal) -> str | None:
    if rate == ZERO:
        return "0"
    if abs(rate - Decimal("0.16")) < Decimal("0.0001"):
        return "16"
    if abs(rate - Decimal("0.08")) < Decimal("0.0001"):
        return "8"
    return None


def _add_transfer(amounts, base, rate, factor_type, amount, notes, label) -> None:
    if factor_type == "Exento":
        amounts["exe"] += base
        return
    key = _rate_key(rate)
    if key == "0":
        amounts["b0"] += base
    elif key == "16":
        amounts["b16"] += base
        amounts["i16"] += amount
    elif key == "8":
        amounts["b8"] += base
        amounts["i8"] += amount
    else:
        amounts["b16"] += base
        amounts["i16"] += amount
        notes.append(f"{label}: IVA a la tasa {rate}; se puso en 16%.")


@dataclass(slots=True)
class Payment:
    paid: date
    document: str
    paid_amount: Decimal
    """ImpPagado en la moneda de la factura."""
    amounts: dict[str, Decimal] | None
    """Desglose en pesos de lo pagado (Pagos 2.0), o None si hay que prorratear la factura."""
    isr_withheld: bool = False


@dataclass(slots=True)
class Cfdi:
    path: Path
    uuid: str
    kind: str
    method: str
    issued: date | None
    issuer: str
    issuer_name: str
    regime: str
    total: Decimal
    amounts: dict[str, Decimal]
    operation: str
    payments: list[Payment] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _operation(root, issuer, amounts) -> str:
    if amounts["ret_isr"] <= ZERO:
        return "85"
    keys = [concept.get("ClaveProdServ", "") for concept in _children(_child(root, "Conceptos"), "Concepto")]
    if issuer.get("RegimenFiscal", "") == "606" or any(key.startswith("8013") for key in keys):
        return "06"
    return "03"


def read_cfdi(path: Path, rfc: str) -> Cfdi | None:
    """Factura, nota de crédito o complemento recibido por la empresa; None si no aplica."""

    try:
        content = path.read_bytes()
        if len(content) < MIN_XML_BYTES:
            return None
        root = etree.fromstring(content, _PARSER)
    except (OSError, etree.XMLSyntaxError, ValueError):
        return None
    if _local(root) != "Comprobante":
        return None
    kind = root.get("TipoDeComprobante", "").upper()
    if kind not in ("I", "E", "P"):
        return None
    receiver = _child(root, "Receptor")
    if receiver is None or receiver.get("Rfc", "").upper() != rfc:
        return None
    stamp = next((node for node in root.iter() if _local(node) == "TimbreFiscalDigital"), None)
    uuid = (stamp.get("UUID", "") if stamp is not None else "").upper()
    if not uuid:
        return None
    issuer = _child(root, "Emisor")
    rate = _dec(root.get("TipoCambio")) or ONE
    amounts = _empty()
    notes: list[str] = []
    label = f"{path.name}"

    if kind in ("I", "E"):
        taxes = _child(root, "Impuestos")
        for transfer in _children(_child(taxes, "Traslados"), "Traslado"):
            if transfer.get("Impuesto") == "002":
                _add_transfer(
                    amounts, _dec(transfer.get("Base")) * rate, _dec(transfer.get("TasaOCuota")),
                    transfer.get("TipoFactor", ""), _dec(transfer.get("Importe")) * rate, notes, label,
                )
        for withholding in _children(_child(taxes, "Retenciones"), "Retencion"):
            key = {"001": "ret_isr", "002": "ret_iva"}.get(withholding.get("Impuesto", ""))
            if key:
                amounts[key] += _dec(withholding.get("Importe")) * rate
        for concept in _children(_child(root, "Conceptos"), "Concepto"):
            concept_taxes = _child(concept, "Impuestos")
            has_vat = concept_taxes is not None and any(
                node.get("Impuesto") == "002" for node in _children(_child(concept_taxes, "Traslados"), "Traslado")
            )
            if not has_vat:
                amounts["noobj"] += (_dec(concept.get("Importe")) - _dec(concept.get("Descuento"))) * rate
        if taxes is None and not _children(_child(root, "Conceptos"), "Concepto"):
            amounts["noobj"] += (_dec(root.get("SubTotal")) - _dec(root.get("Descuento"))) * rate

    cfdi = Cfdi(
        path=path, uuid=uuid, kind=kind, method=root.get("MetodoPago", "").upper(),
        issued=_date(root.get("Fecha", "")), issuer=(issuer.get("Rfc", "") if issuer is not None else "").upper(),
        issuer_name=issuer.get("Nombre", "") if issuer is not None else "",
        regime=issuer.get("RegimenFiscal", "") if issuer is not None else "",
        total=_dec(root.get("Total")) * rate, amounts=amounts,
        operation=_operation(root, issuer if issuer is not None else root, amounts), notes=notes,
    )
    if kind == "P":
        cfdi.payments = _payments(root, label, notes)
    return cfdi


def _payments(root, label: str, notes: list[str]) -> list[Payment]:
    found: list[Payment] = []
    for payment in (node for node in root.iter() if _local(node) == "Pago"):
        paid = _date(payment.get("FechaPago", ""))
        if paid is None:
            continue
        rate = _dec(payment.get("TipoCambioP")) or ONE
        version_2 = payment.getparent() is not None and payment.getparent().get("Version") == "2.0"
        for document in _children(payment, "DoctoRelacionado"):
            paid_amount = _dec(document.get("ImpPagado"))
            taxes = _child(document, "ImpuestosDR")
            amounts = None
            isr = False
            if version_2:
                to_pesos = rate / (_dec(document.get("EquivalenciaDR")) or ONE)
                amounts = _empty()
                if taxes is None:
                    amounts["noobj"] += paid_amount * to_pesos
                else:
                    for transfer in _children(_child(taxes, "TrasladosDR"), "TrasladoDR"):
                        if transfer.get("ImpuestoDR") == "002":
                            _add_transfer(
                                amounts, _dec(transfer.get("BaseDR")) * to_pesos, _dec(transfer.get("TasaOCuotaDR")),
                                transfer.get("TipoFactorDR", ""), _dec(transfer.get("ImporteDR")) * to_pesos,
                                notes, label,
                            )
                    for withholding in _children(_child(taxes, "RetencionesDR"), "RetencionDR"):
                        tax = withholding.get("ImpuestoDR", "")
                        if tax == "002":
                            amounts["ret_iva"] += _dec(withholding.get("ImporteDR")) * to_pesos
                        elif tax == "001":
                            amounts["ret_isr"] += _dec(withholding.get("ImporteDR")) * to_pesos
                            isr = True
            found.append(Payment(paid, document.get("IdDocumento", "").upper(), paid_amount, amounts, isr))
    return found


def collect(folder: Path, rfc: str, workers: int = 16) -> tuple[dict[str, Cfdi], int]:
    """Todos los CFDI recibidos de la carpeta de la empresa, sin repetir folios."""

    files = [path for path in folder.rglob("*.xml") if "Error" not in path.relative_to(folder).parts]
    with ThreadPoolExecutor(workers) as pool:
        read = list(pool.map(lambda path: read_cfdi(path, rfc.upper()), files))
    found: dict[str, Cfdi] = {}
    for cfdi in read:
        if cfdi is not None:
            found.setdefault(cfdi.uuid, cfdi)
    return found, len(files)


# ----------------------------------------------------------------------
# Cédula de impuestos
# ----------------------------------------------------------------------


@dataclass(slots=True)
class CedulaRow:
    uuid: str
    enters: bool
    category: str
    month_vat: Decimal
    invoice_vat: Decimal
    total: Decimal
    complement: Decimal
    method: str


def read_cedula(path: Path, year: int, month: int) -> list[CedulaRow] | None:
    """Renglones de la hoja «MM Recibidas» de la cédula, o None si no tiene ese mes."""

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        name = f"{month:02d} Recibidas"
        if name not in book.sheetnames:
            return None
        rows = book[name].iter_rows(values_only=True)
        header = None
        for row in rows:
            cells = [str(value).strip() if value is not None else "" for value in row]
            if "UUID" in cells and "¿Entra?" in cells:
                header = {value: index for index, value in enumerate(cells) if value}
                break
        if header is None:
            raise ValueError(f"La hoja «{name}» de la cédula no tiene las columnas UUID y ¿Entra?.")

        def get(row, column):
            index = header.get(column)
            return row[index] if index is not None and index < len(row) else None

        found = []
        for row in rows:
            uuid = str(get(row, "UUID") or "").strip().upper()
            if len(uuid) != 36:
                continue
            found.append(CedulaRow(
                uuid=uuid,
                enters=str(get(row, "¿Entra?") or "").strip().lower() in ("sí", "si"),
                category=str(get(row, "Categoría") or ""),
                month_vat=_dec(get(row, "IVA del mes")),
                invoice_vat=_dec(get(row, "IVA 16% factura")) + _dec(get(row, "IVA 8% factura")),
                total=_dec(get(row, "Total")),
                complement=_dec(get(row, "Importe complemento")),
                method=str(get(row, "Método") or "").strip().upper(),
            ))
        return found
    finally:
        book.close()


@dataclass(slots=True)
class PaidRow:
    uuid: str
    method: str
    issued: date | None
    total: Decimal
    paid: date | None
    complement_date: date | None
    complement: Decimal
    status: str


PAYMENT_COLUMNS = ("UUID", "Fecha Pago", "Fecha CP")


def _cell_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return _date(str(value)) if value not in (None, "") else None


def read_payment_control(path: Path) -> dict[str, PaidRow] | None:
    """
    Control de pagos de las facturas recibidas: la hoja que tenga las columnas
    UUID, Fecha Pago y Fecha CP (por ejemplo «CFDI Microsip» del Excel de
    Bancos). None si el libro no tiene una hoja así.
    """

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in book.worksheets:
            rows = sheet.iter_rows(values_only=True)
            header = None
            for _ in range(12):
                row = next(rows, None)
                if row is None:
                    break
                cells = [str(value).strip() if value is not None else "" for value in row]
                if all(column in cells for column in PAYMENT_COLUMNS):
                    header = {}
                    for index, value in enumerate(cells):
                        if value:
                            header.setdefault(value, index)
                    break
            if header is None:
                continue

            def get(row, column):
                index = header.get(column)
                return row[index] if index is not None and index < len(row) else None

            found: dict[str, PaidRow] = {}
            for row in rows:
                uuid = str(get(row, "UUID") or "").strip().upper()
                if len(uuid) != 36:
                    continue
                found[uuid] = PaidRow(
                    uuid=uuid,
                    method=str(get(row, "Metodo de Pago") or get(row, "Método de Pago") or "").strip().upper(),
                    issued=_cell_date(get(row, "Fecha")),
                    total=_dec(get(row, "Total MXN") if get(row, "Total MXN") is not None else get(row, "Total XML")),
                    paid=_cell_date(get(row, "Fecha Pago")),
                    complement_date=_cell_date(get(row, "Fecha CP")),
                    complement=_dec(get(row, "Importe CP")),
                    status=str(get(row, "Estatus SAT") or "").strip().upper(),
                )
            if found and not any(row.paid or row.complement_date for row in found.values()):
                raise ValueError(
                    f"La hoja «{sheet.title}» no tiene fechas de pago calculadas: ábrala en Excel, "
                    "espere a que calcule y guárdela."
                )
            return found
        return None
    finally:
        book.close()


# ----------------------------------------------------------------------
# Cálculo
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Entry:
    """Lo que un CFDI aporta a la DIOT de un mes."""

    month: str
    source: str
    cfdi: Cfdi
    paid: date | None
    share: Decimal
    operation: str
    amounts: dict[str, Decimal]


@dataclass(slots=True)
class MonthResult:
    month: str
    source: str
    entries: list[Entry] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    """Renglones de la DIOT: 54 campos ya en texto."""
    names: list[str] = field(default_factory=list)
    """Nombre del proveedor de cada renglón."""
    cedula_vat: Decimal | None = None


@dataclass(slots=True)
class DiotResult:
    rfc: str
    months: list[MonthResult] = field(default_factory=list)
    review: list[tuple[str, str, str, str]] = field(default_factory=list)
    """(mes, folio, proveedor, qué revisar)."""
    xml_count: int = 0
    cancelled: int = 0
    metadata_rows: int = 0


def _month_key(value: date | None) -> str:
    return f"{value.year:04d}-{value.month:02d}" if value else ""


def _months(start: date, end: date) -> list[str]:
    keys, year, month = [], start.year, start.month
    while (year, month) <= (end.year, end.month):
        keys.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return keys


def month_label(key: str) -> str:
    year, month = key.split("-")
    return f"{MONTHS[int(month) - 1]} {year}"


def _scaled(amounts: dict[str, Decimal], share: Decimal) -> dict[str, Decimal]:
    return {name: value * share for name, value in amounts.items()}


def _credit_note(amounts: dict[str, Decimal]) -> dict[str, Decimal]:
    """Una nota de crédito: la base va a devoluciones y lo demás resta."""

    result = {name: -value for name, value in amounts.items()}
    result["dev16"], result["b16"] = amounts["b16"], ZERO
    result["dev8"], result["b8"] = amounts["b8"], ZERO
    return result


def _third_party(rfc: str) -> str:
    if rfc == FOREIGN_RFC:
        return "05"
    if rfc == GLOBAL_RFC:
        return "15"
    return "04"


def _pesos(value: Decimal) -> int:
    return int(value.quantize(ONE, rounding=ROUND_HALF_UP))


def _rows(result: DiotResult, month: MonthResult) -> None:
    groups: dict[tuple[str, str, str], dict[str, Decimal]] = defaultdict(_empty)
    names: dict[tuple[str, str, str], str] = {}
    for entry in month.entries:
        third = _third_party(entry.cfdi.issuer)
        operation = "87" if third == "15" else entry.operation
        key = (third, operation, entry.cfdi.issuer)
        names.setdefault(key, entry.cfdi.issuer_name)
        for name, value in entry.amounts.items():
            groups[key][name] += value
    label = month_label(month.month)
    for key in sorted(groups, key=lambda item: (names[item], item)):
        third, operation, rfc = key
        totals = groups[key]
        fields = [""] * len(FIELDS)
        fields[0], fields[1] = third, operation
        fields[2] = rfc if third == "04" else ""
        for name, number in AMOUNT_FIELD.items():
            value = _pesos(totals[name])
            if value < 0:
                result.review.append((label, "", names[key], f"{AMOUNT_NAMES[name]} quedó negativo ({value:,}) por notas de crédito; se dejó en blanco."))
                value = 0
            fields[number - 1] = str(value) if value else ""
        fields[53] = "01"
        if third == "05":
            result.review.append((label, "", names[key], "Proveedor extranjero: capture número de identificación fiscal, nombre y país."))
        elif third == "15":
            result.review.append((label, "", names[key], "Comprobante a público en general: se reportó como proveedor global."))
        month.rows.append(fields)
        month.names.append(names[key])


def build(
    cfdis: dict[str, Cfdi],
    rfc: str,
    start: date,
    end: date,
    statuses: dict[str, str] | None = None,
    cedula: Path | None = None,
    control: dict[str, PaidRow] | None = None,
) -> DiotResult:
    statuses = statuses or {}
    result = DiotResult(rfc=rfc.upper(), metadata_rows=len(statuses))

    def cancelled(uuid: str) -> bool:
        return str(statuses.get(uuid, "1")).strip() == "0"

    for key in _months(start, end):
        year, number = (int(part) for part in key.split("-"))
        label = month_label(key)
        rows = read_cedula(cedula, year, number) if cedula else None
        source = "Cédula de impuestos" if rows is not None else "Control de pagos" if control is not None else "XML"
        month = MonthResult(month=key, source=source)

        if rows is not None:
            month.cedula_vat = sum((row.month_vat for row in rows if row.enters), ZERO)
            for row in rows:
                if not row.enters:
                    continue
                cfdi = cfdis.get(row.uuid)
                if cfdi is None:
                    result.review.append((label, row.uuid, "", f"Está en la cédula pero no hay XML; IVA del mes {row.month_vat:,.2f} no entró."))
                    continue
                if cfdi.kind == "E":
                    continue  # las notas de crédito van abajo, por su fecha
                if row.invoice_vat > ZERO:
                    share = row.month_vat / row.invoice_vat
                elif row.method == "PPD" and row.total > ZERO and row.complement > ZERO:
                    share = row.complement / row.total
                else:
                    share = ONE
                month.entries.append(Entry(key, row.category or "Cédula", cfdi, None, share, cfdi.operation, _scaled(cfdi.amounts, share)))
        elif control is not None:
            for row in control.values():
                cfdi = cfdis.get(row.uuid)
                if cfdi is None or cfdi.kind != "I" or cancelled(row.uuid) or row.status.startswith("CANCEL"):
                    continue
                if cfdi.method == "PUE":
                    issued = cfdi.issued or row.issued
                    # Un pago anterior a la factura es anticipo: entra en el mes de la factura.
                    effective = max(row.paid, issued) if row.paid and issued else None
                    if _month_key(effective) != key:
                        if _month_key(issued) == key and row.paid is None:
                            result.review.append((label, cfdi.uuid, cfdi.issuer_name, "Factura PUE del mes sin pago en el control de pagos; no entró."))
                        continue
                    month.entries.append(Entry(key, "Factura PUE pagada", cfdi, row.paid, ONE, cfdi.operation, dict(cfdi.amounts)))
                elif cfdi.method == "PPD":
                    if _month_key(row.complement_date) == key:
                        total = cfdi.total or row.total
                        share = row.complement / total if total and ZERO < row.complement < total - Decimal("0.01") else ONE
                        month.entries.append(Entry(key, "Factura PPD con complemento", cfdi, row.complement_date, share, cfdi.operation, _scaled(cfdi.amounts, share)))
                    elif _month_key(row.paid) == key and row.complement_date is None:
                        result.review.append((label, cfdi.uuid, cfdi.issuer_name, "Factura PPD pagada en el mes sin complemento de pago; no entró."))
            missing = [row for row in control.values() if row.uuid not in cfdis and (
                _month_key(row.paid) == key or _month_key(row.complement_date) == key) and not row.status.startswith("CANCEL")]
            for row in missing:
                result.review.append((label, row.uuid, "", "Está pagada en el control de pagos pero no hay XML descargado."))
            for cfdi in cfdis.values():
                if (cfdi.kind == "I" and cfdi.uuid not in control and _month_key(cfdi.issued) == key
                        and not cancelled(cfdi.uuid)):
                    result.review.append((label, cfdi.uuid, cfdi.issuer_name, f"Factura {cfdi.method} del mes que no está en el control de pagos; no entró."))
        else:
            for cfdi in cfdis.values():
                if cancelled(cfdi.uuid):
                    continue
                if cfdi.kind == "I" and cfdi.method == "PUE" and _month_key(cfdi.issued) == key:
                    month.entries.append(Entry(key, "Factura PUE", cfdi, cfdi.issued, ONE, cfdi.operation, dict(cfdi.amounts)))
                elif cfdi.kind == "P":
                    for payment in cfdi.payments:
                        if _month_key(payment.paid) != key:
                            continue
                        invoice = cfdis.get(payment.document)
                        if payment.amounts is not None:
                            amounts = payment.amounts
                            share = (payment.paid_amount / invoice.total) if invoice and invoice.total else ONE
                        elif invoice is not None and invoice.total > ZERO:
                            share = payment.paid_amount / invoice.total
                            amounts = _scaled(invoice.amounts, share)
                        else:
                            result.review.append((label, cfdi.uuid, cfdi.issuer_name, f"Complemento sin desglose de impuestos y sin el XML de la factura {payment.document}; no entró ({payment.paid_amount:,.2f})."))
                            continue
                        operation = invoice.operation if invoice else ("03" if payment.isr_withheld else "85")
                        source = Entry(key, "Complemento de pago", invoice or cfdi, payment.paid, share, operation, amounts)
                        source.cfdi = Cfdi(
                            path=cfdi.path, uuid=cfdi.uuid, kind="P", method="", issued=cfdi.issued,
                            issuer=cfdi.issuer, issuer_name=cfdi.issuer_name, regime=cfdi.regime,
                            total=ZERO, amounts=amounts, operation=operation,
                        )
                        month.entries.append(source)

        for cfdi in cfdis.values():
            if cfdi.kind == "E" and _month_key(cfdi.issued) == key and not cancelled(cfdi.uuid):
                month.entries.append(Entry(key, "Nota de crédito", cfdi, cfdi.issued, ONE, cfdi.operation, _credit_note(cfdi.amounts)))

        for entry in month.entries:
            for note in entry.cfdi.notes:
                result.review.append((label, entry.cfdi.uuid, entry.cfdi.issuer_name, note))
        _rows(result, month)
        result.months.append(month)

    result.cancelled = sum(1 for cfdi in cfdis.values() if cancelled(cfdi.uuid))
    return result


def make_diot(
    base: Path | str,
    rfc: str,
    start: date,
    end: date,
    payments_file: Path | str | None = None,
) -> DiotResult:
    """
    payments_file: opcional. Una cédula de impuestos (hojas «MM Recibidas»)
    o un Excel con el control de pagos (hoja con UUID, Fecha Pago y Fecha CP).
    """

    base = Path(base)
    rfc = rfc.upper()
    cfdis, xml_count = collect(base / "Recibidos" / rfc, rfc)
    _, metadata = saved_metadata(base / "RecibidosMetadata" / rfc)
    statuses = {uuid: str(row.get("Estatus", "")).strip() for uuid, row in metadata.items()}
    cedula = control = None
    if payments_file:
        payments_file = Path(payments_file)
        book = load_workbook(payments_file, read_only=True)
        is_cedula = any(name.endswith(" Recibidas") for name in book.sheetnames)
        book.close()
        if is_cedula:
            cedula = payments_file
        else:
            control = read_payment_control(payments_file)
            if control is None:
                raise ValueError(
                    f"{payments_file.name} no tiene hojas «MM Recibidas» ni una hoja con las columnas "
                    "UUID, Fecha Pago y Fecha CP."
                )
    result = build(cfdis, rfc, start, end, statuses, cedula, control)
    result.xml_count = xml_count
    return result


# ----------------------------------------------------------------------
# Excel y archivo de texto
# ----------------------------------------------------------------------

HEADER_FILL = PatternFill("solid", fgColor="0F766E")
HEADER_FONT = Font(bold=True, color="FFFFFF")
MONEY = "#,##0.00"


def batch_line(fields: list[str]) -> str:
    return "|".join(fields)


def write_text(month: MonthResult, folder: Path, rfc: str) -> Path:
    path = folder / f"DIOT {rfc} {month.month}.txt"
    path.write_text("\n".join(batch_line(row) for row in month.rows) + ("\n" if month.rows else ""), encoding="utf-8")
    return path


def _header(sheet, titles, widths=None, row=1) -> None:
    for column, title in enumerate(titles, start=1):
        cell = sheet.cell(row, column, title)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.column_dimensions[get_column_letter(column)].width = (widths or {}).get(column, 14)
    sheet.freeze_panes = sheet.cell(row + 1, 1)


def _totals(month: MonthResult) -> dict[str, Decimal]:
    totals = _empty()
    for entry in month.entries:
        for name, value in entry.amounts.items():
            totals[name] += value
    return totals


def write_excel(result: DiotResult, output: Path | str) -> list[Path]:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()

    summary = book.active
    summary.title = "Resumen"
    titles = ["Mes", "Origen", "Renglones DIOT", "Facturas PUE", "Complementos", "Notas de crédito",
              "Valor 16%", "IVA 16%", "Valor 8%", "IVA 8%", "Valor 0%", "Exento", "No objeto",
              "Devoluciones", "IVA retenido", "IVA acreditable", "IVA del mes en la cédula", "Diferencia"]
    _header(summary, titles, {1: 16, 2: 20})
    for month in result.months:
        totals = _totals(month)
        count = defaultdict(int)
        for entry in month.entries:
            count["Nota de crédito" if entry.source == "Nota de crédito" else "Complemento de pago" if entry.source == "Complemento de pago" else "PUE"] += 1
        vat = totals["i16"] + totals["i8"]
        cedula = month.cedula_vat
        summary.append([
            month_label(month.month), month.source, len(month.rows), count["PUE"], count["Complemento de pago"],
            count["Nota de crédito"], totals["b16"], totals["i16"], totals["b8"], totals["i8"], totals["b0"],
            totals["exe"], totals["noobj"], totals["dev16"] + totals["dev8"], totals["ret_iva"], vat,
            cedula if cedula is not None else "", (vat - cedula) if cedula is not None else "",
        ])
    for row in summary.iter_rows(min_row=2, min_col=7):
        for cell in row:
            cell.number_format = MONEY
    if result.months and any(month.source != "XML" for month in result.months):
        summary.append([])
        summary.append(["«Cédula de impuestos»: facturas marcadas Sí en la hoja «MM Recibidas». "
                        "«Control de pagos»: PUE por la fecha de pago (o de la factura si se pagó antes) y "
                        "PPD por la fecha del complemento. Las notas de crédito se toman de los XML por su fecha."])

    texts = []
    for month in result.months:
        sheet = book.create_sheet(f"DIOT {month.month}")
        _header(sheet, ["Proveedor", *[f"{number}. {title}" for number, title in enumerate(FIELDS, start=1)],
                        "Línea para el archivo de texto"], {1: 34, 2: 9, 3: 9, 4: 15, 56: 60})
        sheet.row_dimensions[1].height = 75
        for name, fields in zip(month.names, month.rows):
            values = [int(value) if value.isdigit() and index >= 7 else value for index, value in enumerate(fields)]
            sheet.append([name, *values, batch_line(fields)])
        for column in range(9, 56):
            sheet.column_dimensions[get_column_letter(column)].width = 11
        texts.append(write_text(month, output.parent, result.rfc))

    detail = book.create_sheet("Detalle")
    _header(detail, ["Mes", "Origen", "UUID", "Fecha", "Fecha de pago", "RFC", "Proveedor", "Tipo de operación",
                     "Proporción", *[AMOUNT_NAMES[name] for name in AMOUNTS], "Archivo"],
            {3: 38, 7: 34, 8: 22, 21: 50})
    for month in result.months:
        for entry in sorted(month.entries, key=lambda item: (item.cfdi.issuer_name, item.paid or date.min)):
            detail.append([
                month_label(month.month), entry.source, entry.cfdi.uuid, entry.cfdi.issued, entry.paid,
                entry.cfdi.issuer, entry.cfdi.issuer_name, OPERATION.get(entry.operation, entry.operation),
                float(entry.share), *[entry.amounts[name] for name in AMOUNTS], str(entry.cfdi.path),
            ])
    for row in detail.iter_rows(min_row=2):
        row[3].number_format = row[4].number_format = "dd/mm/yyyy"
        row[8].number_format = "0.0000"
        for cell in row[9:20]:
            cell.number_format = MONEY

    review = book.create_sheet("Revisar")
    _header(review, ["Mes", "UUID", "Proveedor", "Qué revisar"], {2: 38, 3: 34, 4: 90})
    for item in result.review:
        review.append(list(item))
    if not result.review:
        review.append(["", "", "", "Sin avisos."])

    book.save(output)
    return texts

"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/diot.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    DIOT (Declaración Informativa de Operaciones con Terceros) a partir de
    los XML recibidos.

    1. Papel de trabajo del mes: una línea por factura, pago o nota de
       crédito con su propuesta (entra, no entra o por validar):
       - PUE: por la fecha de pago del control de pagos; sin control, por
         su fecha. Si no tiene pago registrado, queda por validar.
       - PPD: por el complemento de pago, en proporción a lo pagado. Si se
         pagó sin complemento, queda por validar y con seguimiento.
       - Notas de crédito: devoluciones, por su fecha.
       - Lo que ya se declaró en otro mes no se vuelve a proponer.
       - IMSS e Infonavit no entran (regla del contador).
       Los pagos salen de un Excel con UUID, Fecha Pago y Fecha CP (hoja
       «CFDI Microsip» del Excel de Bancos) o de la cédula de impuestos
       (hojas «MM Recibidas»).
    2. El usuario valida y aplica; las decisiones quedan guardadas.
    3. DIOT: un renglón por proveedor y tipo de operación con los 54
       campos de la carga batch y su archivo de texto.

    Tipo de operación: 03 si la factura retiene ISR, 06 si además es
    arrendamiento (régimen 606 o clave 8013xxxx), 85 en lo demás.
===============================================================================
"""

from __future__ import annotations

import json
import re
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

from reports.missing_xml import metadata_folder, saved_metadata

ZERO = Decimal("0")
ONE = Decimal("1")
FOREIGN_RFC = "XEXX010101000"
GLOBAL_RFC = "XAXX010101000"
EXCLUDED = {"IMS421231I45": "IMSS", "INF7205011ZA": "Infonavit"}
"""Por regla no entran en la DIOT; si hiciera falta, se pueden marcar «Sí entra»."""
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
    folio: str = ""
    """Serie y folio de la factura, como los anota el complemento."""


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
    folio: str = ""
    """Serie y folio internos."""


def _operation(root, issuer, amounts) -> str:
    if amounts["ret_isr"] <= ZERO:
        return "85"
    keys = [concept.get("ClaveProdServ", "") for concept in _children(_child(root, "Conceptos"), "Concepto")]
    if issuer.get("RegimenFiscal", "") == "606" or any(key.startswith("8013") for key in keys):
        return "06"
    return "03"


def read_root(path: Path):
    """Raíz del CFDI, o None si el archivo no es un CFDI legible."""

    try:
        content = path.read_bytes()
        if len(content) < MIN_XML_BYTES:
            return None
        root = etree.fromstring(content, _PARSER)
    except (OSError, etree.XMLSyntaxError, ValueError):
        return None
    return root if _local(root) == "Comprobante" else None


def stamp_uuid(root) -> str:
    stamp = next((node for node in root.iter() if _local(node) == "TimbreFiscalDigital"), None)
    return (stamp.get("UUID", "") if stamp is not None else "").upper()


def read_cfdi(path: Path, rfc: str) -> Cfdi | None:
    """Factura, nota de crédito o complemento recibido por la empresa; None si no aplica."""

    root = read_root(path)
    return None if root is None else parse_cfdi(root, path, rfc)


def parse_cfdi(root, path: Path, rfc: str, issued: bool = False) -> Cfdi | None:
    """
    Datos de un CFDI de la empresa. «issuer» es la contraparte: el proveedor
    en los recibidos y, con issued=True, el cliente en los emitidos.
    """

    kind = root.get("TipoDeComprobante", "").upper()
    if kind not in ("I", "E", "P"):
        return None
    company, issuer = _child(root, "Receptor"), _child(root, "Emisor")
    if issued:
        company, issuer = issuer, company
    if company is None or company.get("Rfc", "").upper() != rfc:
        return None
    uuid = stamp_uuid(root)
    if not uuid:
        return None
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
        folio=root.get("Serie", "") + root.get("Folio", ""),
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
            found.append(Payment(paid, document.get("IdDocumento", "").upper(), paid_amount, amounts, isr,
                                 document.get("Serie", "") + document.get("Folio", "")))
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
    paid_amount: Decimal = ZERO
    booked: date | None = None
    """Fecha en que contabilidad registró la factura."""
    policy: str = ""
    """Póliza del registro."""
    payment_policy: str = ""


PAYMENT_COLUMNS = ("UUID", "Fecha Pago", "Fecha CP")


def _cell_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return _date(str(value)) if value not in (None, "") else None


def _policy(value) -> str:
    """«C 774»; vacío si el control dice «SIN R», «SIN P» o nada."""

    text = " ".join(str(value or "").upper().split())
    return text if re.fullmatch(r"[A-Z]{1,2} ?\d+", text) else ""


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
                    paid_amount=_dec(get(row, "Pagado")),
                    booked=_cell_date(get(row, "Fecha Reg")),
                    policy=_policy(get(row, "Poliza Reg")),
                    payment_policy=_policy(get(row, "Poliza Pago")),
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
# Papel de trabajo del mes
# ----------------------------------------------------------------------

PUE, PPD, NO_COMPLEMENT, CREDIT = "PUE", "PPD", "SINCP", "NC"
LABELS = {
    PUE: "Factura PUE", PPD: "PPD con complemento de pago",
    NO_COMPLEMENT: "PPD pagada sin complemento", CREDIT: "Nota de crédito",
}


@dataclass(slots=True)
class Entry:
    """Una línea del papel de trabajo: lo que un CFDI aporta a la DIOT del mes."""

    key: str
    """Clave estable para guardar la decisión: tipo, folio y, si aplica, fecha del pago."""
    kind: str
    category: str
    invoice: str
    """Folio de la factura (en un complemento, la factura pagada)."""
    cfdi: Cfdi
    paid: date | None
    share: Decimal
    operation: str
    amounts: dict[str, Decimal]
    default: bool | None = True
    """Decisión inicial: True entra, False no entra, None por validar."""
    reason: str = ""
    """Por qué se propone así (antecedente automático)."""
    enters: bool | None = None
    """Decisión final, ya con lo que validó el usuario."""
    note: str = ""
    """Antecedente que escribió el usuario."""

    @property
    def vat(self) -> Decimal:
        return self.amounts["i16"] + self.amounts["i8"]

    @property
    def value(self) -> Decimal:
        amounts = self.amounts
        return amounts["b16"] + amounts["b8"] + amounts["b0"] + amounts["exe"] + amounts["noobj"] - amounts["dev16"] - amounts["dev8"]


@dataclass(slots=True)
class SourceLine:
    """Un CFDI vigente como lo suma el visor del SAT: PUE por su fecha, complementos por fecha de pago."""

    kind: str
    cfdi: Cfdi
    invoice: str
    paid: date | None
    amounts: dict[str, Decimal]


@dataclass(slots=True)
class Worksheet:
    rfc: str
    month: str
    source: str
    entries: list[Entry] = field(default_factory=list)
    review: list[tuple[str, str, str]] = field(default_factory=list)
    """(folio, proveedor, qué revisar)."""
    cedula_vat: Decimal | None = None
    xml_count: int = 0
    metadata_rows: int = 0
    follow_up: list[dict] = field(default_factory=list)
    """PPD declaradas sin complemento: proveedor, folio, mes y estado."""
    sources: list[SourceLine] = field(default_factory=list)
    """Los XML del mes con el criterio del visor, para la comparativa."""
    received: dict[str, Cfdi] = field(default_factory=dict)
    """Todos los recibidos descargados, de cualquier mes."""
    duplicates: list[str] = field(default_factory=list)
    """Posibles facturas duplicadas entre proveedores que tocan este mes."""

    @property
    def pending(self) -> list[Entry]:
        return [entry for entry in self.entries if entry.enters is None]

    @property
    def included(self) -> list[Entry]:
        return [entry for entry in self.entries if entry.enters]


def month_label(key: str) -> str:
    year, month = key.split("-")
    return f"{MONTHS[int(month) - 1]} {year}"


def _month_key(value: date | None) -> str:
    return f"{value.year:04d}-{value.month:02d}" if value else ""


def _scaled(amounts: dict[str, Decimal], share: Decimal) -> dict[str, Decimal]:
    return {name: value * share for name, value in amounts.items()}


def _credit_note(amounts: dict[str, Decimal]) -> dict[str, Decimal]:
    """Una nota de crédito: la base va a devoluciones y lo demás resta."""

    result = {name: -value for name, value in amounts.items()}
    result["dev16"], result["b16"] = amounts["b16"], ZERO
    result["dev8"], result["b8"] = amounts["b8"], ZERO
    return result


def _complements(cfdis: dict[str, Cfdi], cancelled) -> dict[str, list[tuple[Cfdi, Payment]]]:
    """Complementos vigentes por factura pagada."""

    found: dict[str, list[tuple[Cfdi, Payment]]] = defaultdict(list)
    for cfdi in cfdis.values():
        if cfdi.kind == "P" and not cancelled(cfdi.uuid):
            for payment in cfdi.payments:
                found[payment.document].append((cfdi, payment))
    return found


def source_lines(cfdis: dict[str, Cfdi], month: str, cancelled) -> list[SourceLine]:
    lines = []
    for cfdi in cfdis.values():
        if cancelled(cfdi.uuid):
            continue
        if cfdi.kind == "I" and cfdi.method == "PUE" and _month_key(cfdi.issued) == month:
            lines.append(SourceLine(PUE, cfdi, cfdi.uuid, None, cfdi.amounts))
        elif cfdi.kind == "P":
            for payment in cfdi.payments:
                if _month_key(payment.paid) != month:
                    continue
                amounts = payment.amounts
                if amounts is None:
                    invoice = cfdis.get(payment.document)
                    share = payment.paid_amount / invoice.total if invoice and invoice.total else ZERO
                    amounts = _scaled(invoice.amounts, share) if invoice else _empty()
                lines.append(SourceLine(PPD, cfdi, payment.document, payment.paid, amounts))
    return lines


def build(
    cfdis: dict[str, Cfdi],
    rfc: str,
    month: str,
    statuses: dict[str, str] | None = None,
    cedula: Path | None = None,
    control: dict[str, PaidRow] | None = None,
    declared: dict[str, list[dict]] | None = None,
) -> Worksheet:
    """
    Papel de trabajo del mes («AAAA-MM»). Lo que la app no puede decidir
    (PPD pagada sin complemento, PUE sin pago registrado) queda por validar.
    """

    statuses = statuses or {}
    declared = declared or {}
    year, number = (int(part) for part in month.split("-"))

    def cancelled(uuid: str) -> bool:
        return str(statuses.get(uuid, "1")).strip() == "0"

    rows = read_cedula(cedula, year, number) if cedula else None
    sheet = Worksheet(
        rfc=rfc.upper(), month=month, metadata_rows=len(statuses),
        source="Cédula de impuestos" if rows is not None else "Control de pagos" if control is not None else "XML",
    )
    complements = _complements(cfdis, cancelled)

    def add(kind, cfdi, share=ONE, paid=None, default=True, reason="", category="", extra="", invoice=None, amounts=None):
        invoice = invoice or cfdi
        sheet.entries.append(Entry(
            key=":".join(part for part in (kind, cfdi.uuid, extra) if part),
            kind=kind, category=category or LABELS[kind], invoice=invoice.uuid, cfdi=cfdi,
            paid=paid, share=share, operation=invoice.operation,
            amounts=amounts if amounts is not None else _scaled(cfdi.amounts, share),
            default=default, reason=reason,
        ))

    def no_complement(cfdi, share, paid):
        found = complements.get(cfdi.uuid)
        if found:
            complement, payment = max(found, key=lambda item: item[1].paid)
            add(PPD, cfdi, share, paid, reason=f"Complemento {complement.uuid} con fecha de pago {payment.paid:%d/%m/%Y}; no está en el control de pagos.", extra=paid.isoformat())
        else:
            add(NO_COMPLEMENT, cfdi, share, paid, default=None, reason="Pagada sin complemento de pago: solicitarlo al proveedor.")

    if rows is not None:
        sheet.cedula_vat = sum((row.month_vat for row in rows if row.enters), ZERO)
        for row in rows:
            cfdi = cfdis.get(row.uuid)
            if cfdi is None or cfdi.kind != "I" or cancelled(row.uuid):
                if cfdi is None and row.enters:
                    sheet.review.append((row.uuid, "", f"Está en la cédula pero no hay XML; IVA del mes {row.month_vat:,.2f} no entró."))
                continue
            if row.invoice_vat > ZERO:
                share = row.month_vat / row.invoice_vat
            elif cfdi.method == "PPD" and row.total > ZERO and row.complement > ZERO:
                share = row.complement / row.total
            else:
                share = ONE
            kind = PPD if cfdi.method == "PPD" else PUE
            add(kind, cfdi, share, default=row.enters, reason=f"Cédula: {row.category}", extra=month if kind == PPD else "")
    elif control is not None:
        for row in control.values():
            cfdi = cfdis.get(row.uuid)
            if cfdi is None:
                if month in (_month_key(row.paid), _month_key(row.complement_date)) and not row.status.startswith("CANCEL"):
                    sheet.review.append((row.uuid, "", "Está pagada en el control de pagos pero no hay XML descargado."))
                continue
            if cfdi.kind != "I" or cancelled(row.uuid) or row.status.startswith("CANCEL"):
                continue
            if cfdi.method == "PUE":
                issued = cfdi.issued or row.issued
                # Un pago anterior a la factura es anticipo: entra en el mes de la factura.
                effective = max(row.paid, issued) if row.paid and issued else None
                if effective and _month_key(effective) == month:
                    add(PUE, cfdi, paid=row.paid, reason=f"Pagada el {row.paid:%d/%m/%Y}.")
                elif row.paid is None and _month_key(issued) == month:
                    add(PUE, cfdi, default=None, category="PUE sin pago registrado", reason="PUE del mes sin pago en el control de pagos.")
            elif cfdi.method == "PPD":
                total = cfdi.total or row.total
                if _month_key(row.complement_date) == month:
                    share = row.complement / total if total and ZERO < row.complement < total - Decimal("0.01") else ONE
                    add(PPD, cfdi, share, row.complement_date, reason=f"Complemento con fecha {row.complement_date:%d/%m/%Y}.", extra=row.complement_date.isoformat())
                elif _month_key(row.paid) == month and row.complement_date is None:
                    share = row.paid_amount / total if total and ZERO < row.paid_amount < total - Decimal("0.01") else ONE
                    no_complement(cfdi, share, row.paid)
        for cfdi in cfdis.values():
            if cfdi.kind == "I" and cfdi.uuid not in control and _month_key(cfdi.issued) == month and not cancelled(cfdi.uuid):
                if cfdi.method == "PUE":
                    add(PUE, cfdi, default=None, category="PUE sin pago registrado", reason="La factura no está en el control de pagos.")
                else:
                    sheet.review.append((cfdi.uuid, cfdi.issuer_name, "Factura PPD del mes que no está en el control de pagos."))
    else:
        for cfdi in cfdis.values():
            if cancelled(cfdi.uuid):
                continue
            if cfdi.kind == "I" and cfdi.method == "PUE" and _month_key(cfdi.issued) == month:
                add(PUE, cfdi, paid=cfdi.issued, reason="PUE: se considera pagada en su fecha.")
            elif cfdi.kind == "P":
                for payment in cfdi.payments:
                    if _month_key(payment.paid) != month:
                        continue
                    invoice = cfdis.get(payment.document)
                    share = payment.paid_amount / invoice.total if invoice and invoice.total else ONE
                    amounts = payment.amounts
                    if amounts is None:
                        if invoice is None or not invoice.total:
                            sheet.review.append((cfdi.uuid, cfdi.issuer_name, f"Complemento sin desglose de impuestos y sin el XML de la factura {payment.document}; no entró ({payment.paid_amount:,.2f})."))
                            continue
                        amounts = _scaled(invoice.amounts, share)
                    add(PPD, cfdi, share, payment.paid, reason=f"Complemento con fecha de pago {payment.paid:%d/%m/%Y}.",
                        extra=f"{payment.document}:{payment.paid.isoformat()}", invoice=invoice or cfdi, amounts=amounts)

    for cfdi in cfdis.values():
        if cfdi.kind == "E" and _month_key(cfdi.issued) == month and not cancelled(cfdi.uuid):
            add(CREDIT, cfdi, reason="Va en devoluciones, descuentos y bonificaciones.", amounts=_credit_note(cfdi.amounts))

    for entry in sheet.entries:
        _check_declared(entry, declared, month)
        if entry.cfdi.issuer in EXCLUDED:
            entry.default, entry.reason = False, f"Regla: {EXCLUDED[entry.cfdi.issuer]} no entra en la DIOT."
        for note in entry.cfdi.notes:
            sheet.review.append((entry.cfdi.uuid, entry.cfdi.issuer_name, note))
        if entry.cfdi.issuer == FOREIGN_RFC:
            sheet.review.append((entry.cfdi.uuid, entry.cfdi.issuer_name, "Proveedor extranjero: capture número de identificación fiscal, nombre y país."))
        entry.enters = entry.default
    sheet.entries.sort(key=lambda entry: (entry.enters is not None, entry.cfdi.issuer_name, entry.cfdi.issued or date.min))
    sheet.follow_up = follow_up(cfdis, complements, declared)
    sheet.sources = source_lines(cfdis, month, cancelled)
    return sheet


def _check_declared(entry: Entry, declared: dict[str, list[dict]], month: str) -> None:
    """No contar dos veces lo que ya se declaró en otro mes."""

    previous = [item for item in declared.get(entry.invoice, []) if item.get("mes") != month]
    if not previous or entry.default is False:
        return
    months = ", ".join(month_label(item["mes"]) for item in previous)
    share = sum((Decimal(str(item.get("proporcion", "1"))) for item in previous), ZERO)
    if share >= Decimal("0.999"):
        entry.default = False
        entry.reason = f"Ya se declaró completa en {months}. {entry.reason}".strip()
    elif share + entry.share > Decimal("1.001"):
        entry.default = None
        entry.reason = f"Ya se declaró {share:.0%} en {months}; con esto pasa de 100%. {entry.reason}".strip()


def follow_up(cfdis, complements, declared) -> list[dict]:
    """PPD que se declararon sin complemento y si ya llegó."""

    rows = []
    for invoice, items in declared.items():
        item = next((item for item in items if item.get("tipo") == NO_COMPLEMENT), None)
        if item is None:
            continue
        found = complements.get(invoice)
        if found:
            complement, payment = max(found, key=lambda pair: pair[1].paid)
            status = f"Recibido: {complement.uuid} (pago {payment.paid:%d/%m/%Y})"
        else:
            status = "Pendiente: solicitarlo al proveedor"
        cfdi = cfdis.get(invoice)
        rows.append({
            "folio": invoice, "rfc": item.get("rfc", ""), "proveedor": item.get("proveedor", ""),
            "fecha": cfdi.issued if cfdi else None, "mes": item["mes"], "antecedente": item.get("antecedente", ""),
            "recibido": bool(found), "estado": status,
        })
    return sorted(rows, key=lambda row: (row["recibido"], row["mes"], row["proveedor"]))


def prepare(base: Path | str, rfc: str, month: str, payments_file: Path | str | None = None, folder: Path | None = None) -> Worksheet:
    """Lee XML, metadata, pagos y lo ya declarado, y arma el papel de trabajo con sus decisiones guardadas."""

    base, rfc = Path(base), rfc.upper()
    cfdis, xml_count = collect(base / "Recibidos" / rfc, rfc)
    _, metadata = saved_metadata(metadata_folder(base, "Recibidos", rfc))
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
    declared = load_declared(folder) if folder else {}
    sheet = build(cfdis, rfc, month, statuses, cedula, control, declared)
    sheet.xml_count = xml_count
    sheet.received = cfdis
    if folder:
        apply_decisions(sheet, load_decisions(folder, month))
    from reports import duplicates  # usa este módulo

    bank = duplicates.read_bank(payments_file) if control is not None else None
    sheet.duplicates = duplicates.worksheet_warnings(sheet, duplicates.find(cfdis, statuses, control, bank))
    return sheet


# ----------------------------------------------------------------------
# Decisiones aplicadas y lo declarado
# ----------------------------------------------------------------------


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    temporary.replace(path)


def decisions_path(folder: Path, month: str) -> Path:
    return folder / month / "decisiones.json"


def load_decisions(folder: Path, month: str) -> dict[str, dict]:
    return _read_json(decisions_path(folder, month)).get("decisiones", {})


def save_decisions(sheet: Worksheet, folder: Path) -> None:
    _write_json(decisions_path(folder, sheet.month), {
        "aplicado": datetime.now().isoformat(timespec="seconds"),
        "decisiones": {
            entry.key: {"entra": entry.enters, "antecedente": entry.note}
            for entry in sheet.entries if entry.enters is not None or entry.note
        },
    })


def apply_decisions(sheet: Worksheet, decisions: dict[str, dict]) -> None:
    for entry in sheet.entries:
        saved = decisions.get(entry.key)
        if saved is not None:
            # «Sin decidir» guardado solo trae antecedente: manda la propuesta actual.
            entry.enters = entry.default if saved.get("entra") is None else saved["entra"]
            entry.note = saved.get("antecedente", "")


def load_declared(folder: Path) -> dict[str, list[dict]]:
    return _read_json(folder / "declaradas.json")


def save_declared(sheet: Worksheet, folder: Path) -> None:
    """Registra lo que se declaró en el mes (reemplaza lo que hubiera de ese mismo mes)."""

    declared = load_declared(folder)
    for invoice in list(declared):
        declared[invoice] = [item for item in declared[invoice] if item.get("mes") != sheet.month]
        if not declared[invoice]:
            del declared[invoice]
    for entry in sheet.included:
        declared.setdefault(entry.invoice, []).append({
            "mes": sheet.month, "tipo": entry.kind, "proporcion": str(round(entry.share, 6)),
            "rfc": entry.cfdi.issuer, "proveedor": entry.cfdi.issuer_name, "antecedente": entry.note or entry.reason,
        })
    _write_json(folder / "declaradas.json", declared)


# ----------------------------------------------------------------------
# DIOT
# ----------------------------------------------------------------------


@dataclass(slots=True)
class DiotRow:
    name: str
    rfc: str
    fields: list[str]
    totals: dict[str, Decimal]


def _third_party(rfc: str) -> str:
    return "05" if rfc == FOREIGN_RFC else "15" if rfc == GLOBAL_RFC else "04"


def _pesos(value: Decimal) -> int:
    return int(value.quantize(ONE, rounding=ROUND_HALF_UP))


def diot_rows(entries: list[Entry]) -> tuple[list[DiotRow], list[tuple[str, str]]]:
    """Renglones de la carga batch (por proveedor y tipo de operación) y avisos."""

    groups: dict[tuple[str, str, str], dict[str, Decimal]] = defaultdict(_empty)
    names: dict[tuple[str, str, str], str] = {}
    for entry in entries:
        third = _third_party(entry.cfdi.issuer)
        key = (third, "87" if third == "15" else entry.operation, entry.cfdi.issuer)
        names.setdefault(key, entry.cfdi.issuer_name)
        for name, value in entry.amounts.items():
            groups[key][name] += value
    rows, warnings = [], []
    for key in sorted(groups, key=lambda item: (names[item], item)):
        third, operation, rfc = key
        totals = groups[key]
        fields = [""] * len(FIELDS)
        fields[0], fields[1], fields[53] = third, operation, "01"
        fields[2] = rfc if third == "04" else ""
        for name, number in AMOUNT_FIELD.items():
            value = _pesos(totals[name])
            if value < 0:
                warnings.append((names[key], f"{AMOUNT_NAMES[name]} quedó negativo ({value:,}) por notas de crédito; se dejó en blanco."))
                value = 0
            fields[number - 1] = str(value) if value else ""
        if not any(fields[number - 1] for number in AMOUNT_FIELD.values()):
            warnings.append((names[key], "Sin importes: no se puso el renglón."))
            continue
        rows.append(DiotRow(names[key], rfc, fields, totals))
    return rows, warnings


def batch_line(fields: list[str]) -> str:
    return "|".join(fields)


def write_text(rows: list[DiotRow], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(batch_line(row.fields) + "\n" for row in rows), encoding="utf-8")
    return path


# ----------------------------------------------------------------------
# Excel
# ----------------------------------------------------------------------

HEADER_FILL = PatternFill("solid", fgColor="0F766E")
HEADER_FONT = Font(bold=True, color="FFFFFF")
STATE_FILLS = {True: PatternFill("solid", fgColor="DCFCE7"), False: PatternFill("solid", fgColor="F1F5F9"), None: PatternFill("solid", fgColor="FEF3C7")}
MONEY = "#,##0.00"
STATE_TEXT = {True: "Sí", False: "No", None: "Por validar"}


def _header(sheet, titles, widths=None) -> None:
    for column, title in enumerate(titles, start=1):
        cell = sheet.cell(1, column, title)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.column_dimensions[get_column_letter(column)].width = (widths or {}).get(column, 14)
    sheet.freeze_panes = "A2"


def totals_of(entries: list[Entry]) -> dict[str, Decimal]:
    totals = _empty()
    for entry in entries:
        for name, value in entry.amounts.items():
            totals[name] += value
    return totals


def write_excel(sheet: Worksheet, output: Path | str, rows: list[DiotRow] | None = None) -> Path:
    """Papel de trabajo del mes y, si ya se generó, la DIOT."""

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    work = book.active
    work.title = "Papel de trabajo"
    _header(work, ["¿Entra?", "Categoría", "Motivo", "Antecedente", "Fecha", "Fecha de pago", "RFC", "Proveedor",
                   "Tipo de operación", "Método", "Proporción", *[AMOUNT_NAMES[name] for name in AMOUNTS],
                   "Folio factura", "Folio CFDI", "Archivo"],
            {1: 12, 2: 28, 3: 50, 4: 40, 8: 34, 9: 24, 23: 38, 24: 38, 25: 50})
    for entry in sheet.entries:
        work.append([
            STATE_TEXT[entry.enters], entry.category, entry.reason, entry.note, entry.cfdi.issued, entry.paid,
            entry.cfdi.issuer, entry.cfdi.issuer_name, OPERATION.get(entry.operation, entry.operation),
            entry.cfdi.method or "P", float(entry.share), *[entry.amounts[name] for name in AMOUNTS],
            entry.invoice, entry.cfdi.uuid, str(entry.cfdi.path),
        ])
        work.cell(work.max_row, 1).fill = STATE_FILLS[entry.enters]
    for row in work.iter_rows(min_row=2):
        row[4].number_format = row[5].number_format = "dd/mm/yyyy"
        row[10].number_format = "0.0000"
        for cell in row[11:22]:
            cell.number_format = MONEY
    work.auto_filter.ref = work.dimensions

    if rows is not None:
        diot = book.create_sheet(f"DIOT {sheet.month}", 0)
        _header(diot, ["Proveedor", *[f"{number}. {title}" for number, title in enumerate(FIELDS, start=1)],
                       "Línea para el archivo de texto"], {1: 34, 2: 9, 3: 9, 4: 15, 56: 60})
        diot.row_dimensions[1].height = 75
        for row in rows:
            diot.append([row.name, *[int(value) if index >= 7 and value.isdigit() else value for index, value in enumerate(row.fields)], batch_line(row.fields)])
        book.active = 0

    summary = book.create_sheet("Resumen")
    _header(summary, ["Concepto", "Facturas", *[AMOUNT_NAMES[name] for name in AMOUNTS], "IVA acreditable"], {1: 30})
    groups = [("Entra en la DIOT", sheet.included), ("No entra", [entry for entry in sheet.entries if entry.enters is False]),
              ("Por validar", sheet.pending)]
    for label in dict.fromkeys(entry.category for entry in sheet.included):
        groups.append((f"  Entra: {label}", [entry for entry in sheet.included if entry.category == label]))
    for label, entries in groups:
        totals = totals_of(entries)
        summary.append([label, len(entries), *[totals[name] for name in AMOUNTS], totals["i16"] + totals["i8"]])
    if sheet.cedula_vat is not None:
        summary.append(["IVA del mes en la cédula", "", *[""] * len(AMOUNTS), sheet.cedula_vat])
    for row in summary.iter_rows(min_row=2, min_col=3):
        for cell in row:
            cell.number_format = MONEY

    if sheet.follow_up:
        follow = book.create_sheet("Seguimiento complementos")
        _header(follow, ["Estado", "Proveedor", "RFC", "Folio factura", "Fecha factura", "Declarada en", "Antecedente"],
                {1: 60, 2: 34, 3: 15, 4: 38, 7: 50})
        for row in sheet.follow_up:
            follow.append([row["estado"], row["proveedor"], row["rfc"], row["folio"], row["fecha"], month_label(row["mes"]), row["antecedente"]])
            follow.cell(follow.max_row, 1).fill = STATE_FILLS[True if row["recibido"] else None]
            follow.cell(follow.max_row, 5).number_format = "dd/mm/yyyy"
    if sheet.review or sheet.duplicates:
        review = book.create_sheet("Revisar")
        _header(review, ["Folio", "Proveedor", "Qué revisar"], {1: 38, 2: 34, 3: 90})
        for text in sheet.duplicates:
            review.append(["", "", f"Posible factura duplicada: {text}"])
        for item in sheet.review:
            review.append(list(item))

    book.save(output)
    return output

"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/xml_rules.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Validación de los XML recibidos. Cada regla dice qué está mal, con qué
    fundamento y qué pedir. Los grupos son:

    1. Técnicas y de estructura      4. Comerciales e impuestos
    2. Emisor y receptor             5. Retenciones
    3. Pago y forma de pago          6. EFOS (69-B)

    «Corregir» incumple un requisito; «Revisar» puede estar bien y lo decide
    el contador. El XML no demuestra que la operación sea real (CFF 29-A,
    fracción IX) ni que el gasto sea indispensable (LISR 27, fracción I).

    Este módulo no lee carpetas ni pantallas: eso lo hace xml_review.py.
===============================================================================
"""

from __future__ import annotations

import base64
import html
import re
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import load_der_public_key
from lxml import etree

from reports import diot, duplicates, efos_69b, resico
from reports.diot import ONE, ZERO, _child, _children, _date, _dec, _local
from shared.paths import Paths

FIX, REVIEW, NOTE = "Corregir", "Revisar", "OK con observaciones"
LEVELS = (FIX, REVIEW, NOTE)
GROUPS = {
    1: "Técnicas y de estructura", 2: "Emisor y receptor", 3: "Pago y forma de pago",
    4: "Comerciales e impuestos", 5: "Retenciones", 6: "EFOS (69-B)",
}
TOLERANCE = Decimal("1")
CASH_LIMIT = Decimal("2000")
V4_SINCE = date(2023, 4, 1)
"""Desde esta fecha solo se puede emitir la versión 4.0."""
FUEL_SINCE = date(2026, 5, 1)
"""Primer mes en que todas las gasolineras ya mandaban el complemento de hidrocarburos."""
FUEL = {"15101505", "15101514", "15101515"}
SERVICES = ("80", "81", "82", "84", "85", "86")
"""Familias de clave de producto que suelen ser servicios profesionales."""
PERSON_REGIMES = {"605", "606", "607", "608", "610", "611", "612", "614", "615", "616", "621", "625", "626"}
COMPANY_REGIMES = {"601", "603", "609", "610", "620", "622", "623", "624", "626"}
FREIGHT = ("7810", "7812")
COMMISSION = re.compile(r"\bcomision(es)?\b")
SCRAP = re.compile(r"\b(desperdicios?|chatarra|scrap)\b")


@dataclass(frozen=True, slots=True)
class Rule:
    group: int
    level: str
    name: str
    law: str
    ask: str


RULES: dict[str, Rule] = {
    # 1. Técnicas
    "unreadable": Rule(1, FIX, "No es un CFDI", "CFF 29", "Descargue otra vez el XML."),
    "version": Rule(1, FIX, "Versión de CFDI no vigente", "CFF 29; Anexo 20", "Pida que la sustituyan por un CFDI 4.0."),
    "stamp": Rule(1, FIX, "Sin timbre fiscal", "CFF 29", "Pida el XML timbrado."),
    "missing_data": Rule(1, FIX, "Faltan datos obligatorios", "CFF 29-A", "Pida la sustitución de la factura con los datos completos."),
    "seal": Rule(1, FIX, "El sello no corresponde al contenido", "CFF 29", "El archivo fue modificado: descárguelo del SAT y compárelo."),
    "cancelled_paid": Rule(1, FIX, "Cancelada en el SAT y pagada", "CFF 29-A", "Registre el pago en la factura que la sustituye; si no hay, pídala."),
    # 2. Emisor y receptor
    "receiver": Rule(2, FIX, "El receptor no es la empresa", "CFF 29-A, fracción IV", "No corresponde a la empresa: pida la factura a su nombre."),
    "own": Rule(2, FIX, "Es una factura emitida por la empresa", "CFF 29-A, fracción IV", "Está guardada en Recibidos: va en Emitidos."),
    "receiver_name": Rule(2, FIX, "Nombre del receptor incorrecto", "CFF 29-A, fracción IV", "Pida la sustitución con el nombre de la constancia de situación fiscal."),
    "receiver_zip": Rule(2, FIX, "Código postal del receptor incorrecto", "CFF 29-A, fracción IV", "Pida la sustitución con el código postal fiscal."),
    "receiver_regime": Rule(2, FIX, "Régimen del receptor incorrecto", "CFF 29-A, fracción IV; Miscelánea 2026", "Pida la sustitución con el régimen de la empresa."),
    "use_none": Rule(2, FIX, "Uso del CFDI sin efectos fiscales", "Miscelánea 2026", "Pida la sustitución con el uso que corresponde."),
    "use_returns": Rule(2, REVIEW, "Factura con uso «Devoluciones»", "Miscelánea 2026", "Confirme el uso; si es una compra, pida la sustitución."),
    "use_credit": Rule(2, REVIEW, "Nota de crédito con otro uso", "Miscelánea 2026", "Lo usual es G02, devoluciones, descuentos o bonificaciones."),
    "issuer_regime": Rule(2, REVIEW, "Régimen del emisor no corresponde a su RFC", "CFF 29-A, fracción I", "Pida la constancia de situación fiscal del proveedor."),
    "two_regimes": Rule(2, REVIEW, "Proveedor con dos regímenes en el año", "LISR 113-E", "Pida la constancia de situación fiscal del proveedor."),
    # 3. Pago
    "cash": Rule(3, FIX, "Pago en efectivo mayor a $2,000", "LISR 27, fracción III", "Si se pagó con transferencia, cheque o tarjeta, pida corregir la forma de pago."),
    "fuel_cash": Rule(3, FIX, "Combustible pagado en efectivo", "LISR 27, fracción III", "Si se pagó con tarjeta o transferencia, pida corregir la forma de pago."),
    "fuel_permit": Rule(3, FIX, "Combustible sin complemento de hidrocarburos", "LISR 27, fracción III; Miscelánea 2026", "Pida la sustitución con el complemento."),
    "cash_complement": Rule(3, FIX, "Complemento de pago en efectivo mayor a $2,000", "LISR 27, fracción III", "Pida corregir la forma de pago del complemento."),
    "pue_99": Rule(3, FIX, "PUE con forma de pago 99", "Miscelánea 2026", "Pida la sustitución con la forma de pago real, o como PPD si no se había pagado."),
    "ppd_form": Rule(3, FIX, "PPD con forma de pago distinta de 99", "Miscelánea 2026", "Pida la sustitución con forma de pago 99."),
    "no_complement": Rule(3, FIX, "PPD pagada sin complemento de pago", "Miscelánea 2026, regla 2.7.1.32", "Pida el complemento de pago."),
    "repeated": Rule(3, FIX, "Complemento de pago repetido", "Guía de llenado del complemento de pagos", "Pida al proveedor que cancele uno de los dos y que confirme cuál queda vigente."),
    "overpaid": Rule(3, FIX, "Los complementos suman más que la factura", "Guía de llenado del complemento de pagos", "Pida la sustitución del complemento con el importe que se pagó."),
    "complement_99": Rule(3, FIX, "Complemento con forma de pago 99", "Guía de llenado del complemento de pagos", "Pida corregir la forma de pago del complemento."),
    "pue_later": Rule(3, REVIEW, "PUE pagada en un mes posterior", "Miscelánea 2026", "Debió ser PPD. Decida si pide la sustitución."),
    "late_complement": Rule(3, NOTE, "Complemento emitido después del día 5", "Miscelánea 2026, regla 2.7.1.32", "Vuelva a descargar el visor del mes del pago: el SAT lo actualiza con este complemento. Cuando lo haga, presione «Autorizar OK»."),
    "pue_complement": Rule(3, REVIEW, "Complemento de una factura PUE", "Guía de llenado del complemento de pagos", "La factura PUE no lleva complemento: revise que no se duplique el IVA."),
    "pay_month": Rule(3, FIX, "Fecha de pago en otro mes que contabilidad", "LIVA 5, fracción III; Guía de llenado del complemento de pagos", "Compare con el estado de cuenta: si el registro es correcto, pida la sustitución del complemento. El IVA se acredita en el mes del pago."),
    "pay_amount": Rule(3, FIX, "Importe distinto al pagado en contabilidad", "LIVA 5, fracción III; Guía de llenado del complemento de pagos", "Compare con el estado de cuenta: si el registro es correcto, pida la sustitución del complemento."),
    "pay_date": Rule(3, NOTE, "Fecha de pago distinta a contabilidad", "Guía de llenado del complemento de pagos", "Nada: los dos son del mismo mes, que es lo que toma en cuenta el visor del SAT."),
    "pay_missing": Rule(3, REVIEW, "Complemento sin pago en contabilidad", "LIVA 5, fracción III", "Revise si falta registrar el pago o si el complemento no corresponde."),
    "pay_twice": Rule(3, REVIEW, "En contabilidad se pagó más que la factura", "LIVA 5, fracción III", "Revise si se pagó dos veces o si otro proveedor tiene una factura con el mismo folio."),
    # 4. Comerciales e impuestos
    "total": Rule(4, FIX, "El total no cuadra", "Anexo 20", "Pida la sustitución de la factura."),
    "vat_math": Rule(4, FIX, "El IVA no corresponde a su tasa", "LIVA 5, fracción II", "Pida la sustitución de la factura."),
    "vat_rate": Rule(4, FIX, "Tasa de IVA inexistente", "LIVA 1 y 2-A", "Pida la sustitución de la factura."),
    "vat_border": Rule(4, REVIEW, "IVA del 8% de región fronteriza", "Decreto de región fronteriza", "Confirme que la operación fue en la frontera."),
    "credit_alone": Rule(4, REVIEW, "Nota de crédito sin factura relacionada", "Anexo 20", "Pida a qué factura corresponde."),
    "duplicate": Rule(4, REVIEW, "Posible duplicada con otro proveedor", "LISR 27, fracción IV", "Compare las dos facturas antes de acreditar."),
    "other_year": Rule(4, REVIEW, "Factura y pago de distinto ejercicio", "LISR 27, fracciones VIII y XVIII", "Decida en qué ejercicio se deduce."),
    # 5. Retenciones
    "resico": Rule(5, FIX, "RESICO sin ISR del 1.25%", "LISR 113-J y 27, fracción V", "Pida la sustitución con la retención."),
    "resico_rate": Rule(5, FIX, "RESICO con ISR distinto al 1.25%", "LISR 113-J y 27, fracción V", "Pida la sustitución con la retención correcta."),
    "fees": Rule(5, REVIEW, "Posible servicio profesional sin retención", "LISR 106; LIVA 1-A, fracción II a)", "Si es servicio profesional, pida la sustitución con ISR del 10% e IVA de dos terceras partes."),
    "rent": Rule(5, FIX, "Arrendamiento sin ISR del 10%", "LISR 116; LIVA 1-A, fracción II a)", "Pida la sustitución con las retenciones."),
    "isr_rate": Rule(5, REVIEW, "Retención de ISR distinta al 10%", "LISR 106 y 116", "Revise la base de la retención."),
    "vat_two_thirds": Rule(5, REVIEW, "IVA retenido distinto de dos terceras partes", "LIVA 1-A; Reglamento 3, fracción I", "Revise la retención."),
    "vat_services": Rule(5, REVIEW, "Servicio de persona física RESICO sin IVA retenido", "LIVA 1-A, fracción II a); Reglamento 3, fracción I", "Si es servicio personal independiente, pida la sustitución con la retención."),
    "commission": Rule(5, REVIEW, "Comisión de persona física sin IVA retenido", "LIVA 1-A, fracción II d); Reglamento 3, fracción I", "Si es comisionista, pida la sustitución con la retención."),
    "freight": Rule(5, REVIEW, "Transporte de bienes sin IVA del 4%", "LIVA 1-A, fracción II c); Reglamento 3, fracción II", "Si es autotransporte de bienes, pida la sustitución con la retención."),
    "scrap": Rule(5, REVIEW, "Desperdicios sin IVA retenido", "LIVA 1-A, fracción II b)", "Si se compró desperdicio como insumo o para venderlo, pida la retención."),
    # 6. EFOS
    "efos": Rule(6, FIX, "Proveedor en la lista 69-B", "CFF 69-B", "No acredite ni deduzca hasta revisar el caso; reúna el contrato, la entrega y el pago."),
    "efos_bis": Rule(6, FIX, "Proveedor en la lista 69-B Bis", "CFF 69-B Bis", "Revise el caso antes de acreditar."),
}
ORDER = {key: index for index, key in enumerate(RULES)}
CATALOG: dict[str, tuple[str, ...]] = {
    "Archivo no válido": ("unreadable", "version", "stamp", "missing_data", "seal"),
    "Cancelada y pagada": ("cancelled_paid",),
    "No corresponde a la empresa": ("receiver", "own"),
    "Datos de la empresa erróneos": ("receiver_name", "receiver_zip", "receiver_regime"),
    "Uso del CFDI erróneo": ("use_none", "use_returns", "use_credit"),
    "Régimen del proveedor": ("issuer_regime", "two_regimes"),
    "Pago en efectivo": ("cash", "fuel_cash", "cash_complement"),
    "Forma de pago errónea": ("pue_99", "ppd_form", "complement_99"),
    "Combustible sin complemento": ("fuel_permit",),
    "Falta complemento de pago": ("no_complement",),
    "Complemento repetido": ("repeated",),
    "Complemento erróneo": ("overpaid", "pay_amount", "pue_complement"),
    "Actualizar visor": ("late_complement",),
    "Complemento sin pago registrado": ("pay_missing",),
    "Fecha de pago distinta": ("pay_month",),
    "Fecha distinta, mismo mes": ("pay_date",),
    "PUE pagada después": ("pue_later",),
    "Pago mayor a la factura": ("pay_twice",),
    "Total o IVA erróneo": ("total", "vat_math", "vat_rate"),
    "IVA de frontera": ("vat_border",),
    "Nota de crédito sin factura": ("credit_alone",),
    "Posible duplicada": ("duplicate",),
    "Pago de otro ejercicio": ("other_year",),
    "Falta retención": ("resico", "fees", "rent", "vat_services", "commission", "freight", "scrap"),
    "Retención errónea": ("resico_rate", "isr_rate", "vat_two_thirds"),
    "Proveedor en lista 69-B": ("efos", "efos_bis"),
}
"""Clasificación de incidencias: el nombre corto que se ve en la lista. El motivo exacto va en el detalle."""
INCIDENCE = {key: name for name, keys in CATALOG.items() for key in keys}


@dataclass(slots=True)
class Issue:
    key: str
    text: str
    """Qué está mal, en una frase."""

    @property
    def rule(self) -> Rule:
        return RULES[self.key]

    @property
    def incidence(self) -> str:
        return INCIDENCE[self.key]


@dataclass(slots=True)
class PaymentLine:
    day: date
    form: str
    amount: Decimal
    documents: list[tuple[str, Decimal]]


@dataclass(slots=True)
class Xml:
    """Lo que se necesita de un XML para mostrarlo y validarlo."""

    path: Path
    uuid: str = ""
    problem: str = ""
    """Por qué no se pudo leer como CFDI."""
    cancelled_notice: bool = False
    """El SAT entregó un aviso de cancelación en lugar del XML."""
    version: str = ""
    kind: str = ""
    issued: date | None = None
    series: str = ""
    folio: str = ""
    method: str = ""
    form: str = ""
    currency: str = "MXN"
    rate: Decimal = ONE
    subtotal: Decimal = ZERO
    discount: Decimal = ZERO
    total: Decimal = ZERO
    issuer: str = ""
    issuer_name: str = ""
    issuer_regime: str = ""
    receiver: str = ""
    receiver_name: str = ""
    receiver_zip: str = ""
    receiver_regime: str = ""
    use: str = ""
    concepts: list[tuple[str, str, Decimal]] = field(default_factory=list)
    """Clave, descripción e importe."""
    vat: list[tuple[str, Decimal, Decimal, Decimal]] = field(default_factory=list)
    """Tipo de factor, tasa, base e IVA."""
    isr_withheld: Decimal = ZERO
    vat_withheld: Decimal = ZERO
    transferred: Decimal = ZERO
    withheld: Decimal = ZERO
    local_taxes: Decimal = ZERO
    payments: list[PaymentLine] = field(default_factory=list)
    related: bool = False
    replaces: tuple[str, ...] = ()
    """Folios que sustituye (relación 04)."""
    fuel_permit: bool = False
    seal: bool | None = None
    """None si no se pudo comprobar."""
    missing: tuple[str, ...] = ()
    cfdi: diot.Cfdi | None = None

    @property
    def base(self) -> Decimal:
        return self.subtotal - self.discount

    @property
    def vat_total(self) -> Decimal:
        return sum((line[3] for line in self.vat), ZERO)


# ----------------------------------------------------------------------
# Lectura
# ----------------------------------------------------------------------

_SEAL = threading.local()
_PREPARE = threading.Lock()
PREPARE_TRIES = 5
_RSA = b"\x30\x0d\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x01\x01\x05\x00"


class _Local(etree.Resolver):
    """Los «include» de la hoja del SAT se toman de resources/sat, sin internet."""

    def resolve(self, url, public_id, context):
        path = Paths.RESOURCES / "sat" / url.split("/")[-1].lower()
        return self.resolve_filename(str(path), context) if path.exists() else self.resolve_empty(context)


def prepare_seal() -> None:
    """
    Prepara la hoja del SAT para este hilo. libxml2 a veces la lee mal si
    otro hilo está leyendo XML: por eso se hace antes de empezar y se repite.
    """

    source = Paths.RESOURCES / "sat" / "cadenaoriginal_4_0.xslt"
    _SEAL.transform = None
    if not source.exists():
        return
    for _ in range(PREPARE_TRIES):
        parser = etree.XMLParser()
        parser.resolvers.add(_Local())
        try:
            with _PREPARE:
                _SEAL.transform = etree.XSLT(etree.parse(str(source), parser))
            return
        except (etree.XMLSyntaxError, etree.XSLTParseError):
            time.sleep(0.05)


def _original_string(root) -> str | None:
    if not hasattr(_SEAL, "transform"):
        prepare_seal()
    return None if _SEAL.transform is None else str(_SEAL.transform(root))


def _public_key(certificate: bytes):
    """
    Llave pública del certificado. Se toma directo de sus bytes porque
    algunos certificados del SAT traen textos que la librería rechaza.
    """

    at = certificate.find(_RSA)
    if at < 4 or certificate[at - 4:at - 2] != b"\x30\x82":
        return None
    size = int.from_bytes(certificate[at - 2:at], "big")
    return load_der_public_key(certificate[at - 4:at + size])


def check_seal(root) -> bool | None:
    """¿El sello del emisor corresponde al contenido? None si no se puede comprobar."""

    if root.get("Version") != "4.0" or not root.get("Sello") or not root.get("Certificado"):
        return None
    try:
        key = _public_key(base64.b64decode(root.get("Certificado")))
        seal = base64.b64decode(root.get("Sello"))
        original = _original_string(root)
    except (ValueError, TypeError, etree.XSLTError):
        return None
    if key is None or original is None:
        return None
    for last in (False, True):
        try:
            key.verify(seal, original.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
            return True
        except InvalidSignature:
            if not last:  # antes de acusar al archivo, se comprueba con la hoja recién preparada
                prepare_seal()
                original = _original_string(root)
                if original is None:
                    return None
    return False


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def _notice(path: Path, content: bytes) -> Xml | None:
    """Aviso de cancelación: renglones «8|folio fiscal», «9|RFC del emisor»…"""

    text = content.decode("utf-8-sig", "replace")
    rows = dict(line.split("|", 1) for line in text.splitlines() if re.match(r"\d+\|", line))
    if len(rows.get("8", "")) != 36:
        return None
    return Xml(
        path, uuid=rows["8"].strip().upper(), cancelled_notice="cancelado" in rows.get("19", "").lower(),
        kind={"ingreso": "I", "egreso": "E", "pago": "P", "traslado": "T"}.get(rows.get("17", "").strip().lower(), ""),
        issued=_date(rows.get("13", "")), issuer=rows.get("9", "").strip().upper(), issuer_name=_clean(html.unescape(rows.get("10", ""))),
        receiver=rows.get("11", "").strip().upper(), receiver_name=_clean(html.unescape(rows.get("12", ""))),
        total=_dec(rows.get("16", "").replace("$", "").replace(",", "")),
        problem="El archivo no es el XML, sino un texto con sus datos.",
    )


def read(path: Path, rfc: str, issued: bool = False) -> Xml:
    """Un archivo de la carpeta; si no es un CFDI, lo dice en «problem»."""

    try:
        content = path.read_bytes()
    except OSError as error:
        return Xml(path, problem=f"No se pudo leer: {error.strerror or error}")
    try:
        root = etree.fromstring(content, diot._PARSER)
    except (etree.XMLSyntaxError, ValueError):
        head = content[:600].lower()
        return _notice(path, content) or Xml(path, problem=(
            "El archivo está vacío." if not content.strip() else
            "El archivo es una página web, no un XML." if b"<html" in head or b"<!doctype html" in head else "El archivo no es un XML legible."))
    if _local(root) != "Comprobante":
        web = _local(root).lower() == "html"
        return Xml(path, problem="El archivo es una página web, no un XML." if web else "El archivo es un XML, pero no es un CFDI.")
    return _parse(root, path, rfc, issued)


def _parse(root, path: Path, rfc: str, issued: bool) -> Xml:
    issuer, receiver, taxes = _child(root, "Emisor"), _child(root, "Receptor"), _child(root, "Impuestos")
    kind, version = root.get("TipoDeComprobante", "").upper(), root.get("Version", "")
    found = Xml(
        path, uuid=diot.stamp_uuid(root), version=version, kind=kind, issued=_date(root.get("Fecha", "")),
        series=root.get("Serie", ""), folio=root.get("Folio", ""), method=root.get("MetodoPago", "").upper(), form=root.get("FormaPago", ""),
        currency=root.get("Moneda", "") or "MXN", rate=_dec(root.get("TipoCambio")) or ONE, subtotal=_dec(root.get("SubTotal")),
        discount=_dec(root.get("Descuento")), total=_dec(root.get("Total")),
    )
    if issuer is not None:
        found.issuer, found.issuer_name = issuer.get("Rfc", "").strip().upper(), _clean(issuer.get("Nombre"))
        found.issuer_regime = issuer.get("RegimenFiscal", "")
    if receiver is not None:
        found.receiver, found.receiver_name = receiver.get("Rfc", "").strip().upper(), _clean(receiver.get("Nombre"))
        found.receiver_zip, found.receiver_regime = receiver.get("DomicilioFiscalReceptor", ""), receiver.get("RegimenFiscalReceptor", "")
        found.use = receiver.get("UsoCFDI", "")
    found.concepts = [(item.get("ClaveProdServ", ""), _clean(item.get("Descripcion")), _dec(item.get("Importe")) - _dec(item.get("Descuento")))
                      for item in _children(_child(root, "Conceptos"), "Concepto")]
    if taxes is not None:
        found.transferred, found.withheld = _dec(taxes.get("TotalImpuestosTrasladados")), _dec(taxes.get("TotalImpuestosRetenidos"))
        found.vat = [(item.get("TipoFactor", ""), _dec(item.get("TasaOCuota")), _dec(item.get("Base")), _dec(item.get("Importe")))
                     for item in _children(_child(taxes, "Traslados"), "Traslado") if item.get("Impuesto") == "002"]
        for item in _children(_child(taxes, "Retenciones"), "Retencion"):
            if item.get("Impuesto") == "001":
                found.isr_withheld += _dec(item.get("Importe"))
            elif item.get("Impuesto") == "002":
                found.vat_withheld += _dec(item.get("Importe"))
    for node in root.iter():
        name = _local(node)
        if name == "ImpuestosLocales":
            found.local_taxes += _dec(node.get("TotaldeTraslados")) - _dec(node.get("TotaldeRetenciones"))
        elif name == "CfdiRelacionados":
            found.related = True
            if node.get("TipoRelacion") == "04":
                found.replaces += tuple(item.get("UUID", "").upper() for item in _children(node, "CfdiRelacionado"))
        elif name == "HidroYPetro":
            found.fuel_permit = True
        elif name == "Pago" and kind == "P" and (day := _date(node.get("FechaPago", ""))):
            found.payments.append(PaymentLine(day, node.get("FormaDePagoP", ""), _dec(node.get("Monto")), [
                (item.get("IdDocumento", "").upper(), _dec(item.get("ImpPagado"))) for item in _children(node, "DoctoRelacionado")]))
    if not issued:  # los emitidos solo se muestran
        needed = {"RFC del emisor": found.issuer, "nombre del emisor": found.issuer_name, "régimen del emisor": found.issuer_regime,
                  "RFC del receptor": found.receiver, "nombre del receptor": found.receiver_name, "código postal del receptor": found.receiver_zip,
                  "régimen del receptor": found.receiver_regime, "uso del CFDI": found.use, "fecha": found.issued, "conceptos": found.concepts}
        if kind == "I":
            needed |= {"método de pago": found.method, "forma de pago": found.form}
        if version == "4.0":
            found.missing = tuple(name for name, value in needed.items() if not value)
        found.seal = check_seal(root)
        found.cfdi = diot.parse_cfdi(root, path, rfc)
    return found


# ----------------------------------------------------------------------
# Reglas
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Context:
    """Lo que no está en el XML."""

    rfc: str
    today: date
    cancelled: dict[str, date | None] = field(default_factory=dict)
    """Folios cancelados según la metadata, con su fecha."""
    control: dict[str, diot.PaidRow] = field(default_factory=dict)
    """Pagos del Excel de Bancos."""
    bank: list[duplicates.Transfer] | None = None
    lists: list[efos_69b.SatList] = field(default_factory=list)
    payments: dict[str, list[list[tuple[date, Decimal]]]] = field(default_factory=dict)
    """Pagos de los auxiliares por folio de factura (bank_book.read_payments)."""
    compared: dict[str, list[str]] = field(default_factory=dict)
    """Resultado: complementos y facturas PPD con lo que dice cada uno y lo que dice contabilidad."""


def _day(value: date | None) -> str:
    return f"{value:%d/%m/%Y}" if value else ""


def _folio(item: Xml) -> str:
    return item.series + item.folio or item.uuid[:8]


def _join(texts: list[str], limit: int = 4) -> str:
    """«A, B y C»; con muchos, «A, B, C, D y 3 más»."""

    if len(texts) > limit:
        texts = [*texts[:limit], f"{len(texts) - limit} más"]
    return " y ".join(filter(None, (", ".join(texts[:-1]), texts[-1])))


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), ROUND_HALF_UP)


def complement_limit(paid: date) -> date:
    """Día 5 del mes siguiente al pago."""

    return date(paid.year + paid.month // 12, paid.month % 12 + 1, 5)


def _usual(values) -> str:
    """El dato de la empresa es el que traen casi todas sus facturas."""

    counted = Counter(value for value in values if value)
    if not counted:
        return ""
    value, count = counted.most_common(1)[0]
    return value if count * 2 > counted.total() else ""


def check(xmls: list[Xml], context: Context) -> dict[str, list[Issue]]:
    """Lo que está mal en cada folio fiscal recibido; los correctos no aparecen."""

    found: dict[str, list[Issue]] = defaultdict(list)
    by_uuid = {item.uuid: item for item in xmls if item.uuid and not item.problem}
    live = [item for item in by_uuid.values() if item.uuid not in context.cancelled]
    mine = [item for item in live if item.receiver == context.rfc]

    def add(item: Xml, key: str, detail: str = "") -> None:
        found[item.uuid].append(Issue(key, RULES[key].name + (f": {detail}" if detail else "")))

    substitutes = {old: item for item in live for old in item.replaces}
    for item in by_uuid.values():
        paid = context.control.get(item.uuid)
        if item.uuid in context.cancelled and paid and paid.paid:
            when = _day(context.cancelled[item.uuid])
            new = substitutes.get(item.uuid)
            add(item, "cancelled_paid", f"{'cancelada el ' + when + ', ' if when else ''}en Bancos se pagó el {_day(paid.paid)} por {paid.paid_amount:,.2f}"
                + (f"; la sustituye {_folio(new)} del {_day(new.issued)}" if new else "; ningún XML descargado dice que la sustituye"))

    expected = {name: _usual(getattr(item, name) for item in mine) for name in ("receiver_name", "receiver_zip", "receiver_regime")}
    complements: dict[str, list[tuple[Xml, date, Decimal]]] = defaultdict(list)
    for item in mine:
        for payment in item.payments:
            for document, amount in payment.documents:
                complements[document].append((item, payment.day, amount))

    repeated = _repeated(by_uuid, complements, context, add)
    _registered(mine, by_uuid, context, repeated, add)
    for item in live:
        _technical(item, add)
        if item.receiver != context.rfc:
            if item.issuer == context.rfc:
                add(item, "own", "el emisor es la misma empresa y el archivo está en la carpeta de Recibidos")
            else:
                add(item, "receiver", f"dice {item.receiver} {item.receiver_name}".strip())
            continue
        _parties(item, expected, add)
        if item.kind == "I":
            _payment(item, context, complements, repeated, add)
            _withholdings(item, add)
        if item.kind in ("I", "E"):
            _taxes(item, add)
        if item.kind == "E" and not item.related:
            add(item, "credit_alone", f"es por {item.total:,.2f} y no dice a qué factura corresponde")
        if item.kind == "P":
            _complement(item, by_uuid, add)
        for listed in efos_69b.find(context.lists, item.issuer):
            if listed.article == "69-B" and listed.status.split(" ")[0] in ("Definitivo", "Presunto"):
                add(item, "efos", f"{listed.status.lower()}")
            elif listed.article != "69-B":
                add(item, "efos_bis")

    cfdis = {item.uuid: item.cfdi for item in mine if item.cfdi is not None}
    states = {resico.MISSING: "resico", resico.OTHER_RATE: "resico_rate", resico.OTHER_REGIME: "two_regimes"}
    for row in resico.review(cfdis):
        if row.wrong:
            due = f"debía ser {row.expected:,.2f}, el 1.25% de {row.base:,.2f}"
            detail = {resico.MISSING: f"el proveedor es régimen {resico.REGIME} y no trae la retención; {due}", resico.OTHER_RATE: f"retuvo {row.withheld:,.2f}; {due}"}
            add(by_uuid[row.cfdi.uuid], states[row.state], detail.get(row.state, f"esta dice {row.cfdi.regime} y otras {resico.REGIME}"))
    for match in duplicates.find(cfdis, None, context.control, context.bank):
        if match.kind != duplicates.SEPARATE and match.invoice.uuid in by_uuid:
            add(by_uuid[match.invoice.uuid], "duplicate", _duplicate(match))

    for uuid, issues in found.items():
        unique = {(issue.key, issue.text): issue for issue in issues}
        found[uuid] = sorted(unique.values(), key=lambda issue: (LEVELS.index(issue.rule.level), ORDER[issue.key]))
    return dict(found)


def _duplicate(match: duplicates.Finding) -> str:
    """Por qué parece duplicada."""

    other = match.other_name or match.other_rfc
    if match.kind == duplicates.BANK:
        when = f" del {_day(match.paid)}" if match.paid else ""
        return f"en el banco, el pago{when} por {match.total:,.2f} salió a {other} y no a este proveedor"
    folios = _join([f"{one.folio or one.uuid[:8]} del {_day(one.issued)}" for one in match.others])
    if match.kind == duplicates.SUM:
        return f"su total de {match.total:,.2f} es igual a la suma de {len(match.others)} facturas de {other}: {folios}"
    return f"mismo importe, {match.total:,.2f}, que la factura {folios} de {other}"


def _repeated(by_uuid: dict[str, Xml], complements: dict[str, list[tuple[Xml, date, Decimal]]], context: Context, add) -> set[str]:
    """
    Facturas pagadas completas en más de un complemento. Se dice en la
    factura y en cada complemento cuál es el otro.
    """

    found: set[str] = set()
    pairs: dict[tuple[str, str], list[str]] = defaultdict(list)
    for uuid, lines in complements.items():
        invoice = by_uuid.get(uuid)
        if invoice is None or uuid in context.cancelled or invoice.method != "PPD":
            continue
        each: dict[str, Decimal] = defaultdict(lambda: ZERO)
        days: dict[str, date] = {}
        for item, day, amount in lines:
            each[item.uuid] += amount
            days[item.uuid] = day
        if len(each) < 2 or any(abs(amount - invoice.total) > TOLERANCE for amount in each.values()):
            continue
        found.add(uuid)
        ordered = sorted((by_uuid[one] for one in each), key=lambda one: (one.issued or date.min, _folio(one)))
        names = _join([f"{_folio(one)} del {_day(one.issued)}" for one in ordered])
        if len(set(days.values())) == 1:
            text = f"{names} traen el mismo pago del {_day(next(iter(days.values())))} por {invoice.total:,.2f}"
        else:
            told = _join([f"{_folio(one)} dice {_day(days[one.uuid])}" for one in ordered])
            row = context.control.get(uuid)
            books = f"; en contabilidad se pagó el {_day(row.paid)}" if row and row.paid else ""
            text = f"{names} pagan cada uno la factura completa por {invoice.total:,.2f}, con distinta fecha de pago: {told}{books}"
        add(invoice, "repeated", text + ". Ninguno aparece cancelado")
        for one in ordered:
            for other in ordered:
                if one is not other:
                    pairs[one.uuid, other.uuid].append(_folio(invoice))
    for (one, other), invoices in pairs.items():
        twin = by_uuid[other]
        what = f"la factura {invoices[0]} también está pagada" if len(invoices) == 1 else f"las facturas {_join(invoices)} también están pagadas"
        add(by_uuid[one], "repeated", f"{what} en {_folio(twin)} del {_day(twin.issued)}, que tampoco aparece cancelado")
    return found


def _technical(item: Xml, add) -> None:
    if item.version != "4.0" and item.issued and item.issued >= V4_SINCE:
        add(item, "version", item.version or "sin versión")
    if item.missing:
        add(item, "missing_data", ", ".join(item.missing))
    if item.seal is False:
        add(item, "seal")


def _parties(item: Xml, expected: dict[str, str], add) -> None:
    for name in ("receiver_name", "receiver_zip", "receiver_regime"):
        value = getattr(item, name)
        if value and expected[name] and value != expected[name]:
            add(item, name, f"dice {value} y debe decir {expected[name]}")
    if item.kind in ("I", "E") and item.use == "S01":
        add(item, "use_none", "trae uso S01 y debe decir en qué se usa, por ejemplo G03, gastos en general")
    elif item.kind == "I" and item.use == "G02":
        add(item, "use_returns", "trae uso G02, que es para notas de crédito, y es una factura de ingreso")
    elif item.kind == "E" and item.use and item.use != "G02":
        add(item, "use_credit", f"trae uso {item.use} y lo usual es G02")
    regimes = PERSON_REGIMES if len(item.issuer) == 13 else COMPANY_REGIMES
    if item.issuer_regime and item.issuer_regime not in regimes:
        kind = "física" if len(item.issuer) == 13 else "moral"
        add(item, "issuer_regime", f"persona {kind} con régimen {item.issuer_regime}")


def _payment(item: Xml, context: Context, complements: dict[str, list[tuple[Xml, date, Decimal]]], repeated: set[str], add) -> None:
    row = context.control.get(item.uuid)
    paid = row.paid if row else None
    bank = f"; en Bancos se pagó el {_day(paid)}" if paid else ""
    cash = f"{item.total * item.rate:,.2f} con forma de pago 01, efectivo{bank}"
    fuel = any(key in FUEL for key, _, _ in item.concepts)
    if fuel and item.form == "01":
        add(item, "fuel_cash", cash)
    elif item.form == "01" and item.total * item.rate > CASH_LIMIT:
        add(item, "cash", cash)
    if fuel and not item.fuel_permit and item.issued and item.issued >= FUEL_SINCE:
        add(item, "fuel_permit", f"es del {_day(item.issued)} y se exige desde el {_day(FUEL_SINCE)}")
    if item.method == "PUE":
        if item.form == "99":
            add(item, "pue_99", f"dice que ya está pagada, pero su forma de pago es «por definir»{bank}")
        if paid and item.issued and (paid.year, paid.month) > (item.issued.year, item.issued.month):
            add(item, "pue_later", f"es del {_day(item.issued)} y se pagó el {_day(paid)}")
    elif item.method == "PPD":
        if item.form and item.form != "99":
            add(item, "ppd_form", f"trae forma de pago {item.form} y debe ser 99, por definir")
        if item.uuid not in complements:
            if paid and context.today > complement_limit(paid):
                add(item, "no_complement", f"se pagó el {_day(paid)} por {row.paid_amount:,.2f}, el límite para emitirlo fue el {_day(complement_limit(paid))} y no está entre los XML descargados")
        elif item.uuid not in repeated and (said := sum(amount for _, _, amount in complements[item.uuid])) > item.total + TOLERANCE:
            each: dict[str, list] = {}
            for one, _, amount in complements[item.uuid]:
                each.setdefault(one.uuid, [one, ZERO])[1] += amount
            names = _join([f"{_folio(one)} del {_day(one.issued)} por {amount:,.2f}" for one, amount in each.values()])
            books = f"; en contabilidad se pagaron {row.paid_amount:,.2f}" if paid else ""
            add(item, "overpaid", f"la factura es de {item.total:,.2f} y "
                + (f"sus {len(each)} complementos suman {said:,.2f}: {names}" if len(each) > 1 else f"el complemento {names}") + books)
    if paid and item.issued:
        # Una persona física se deduce al pagarla; lo pagado antes lleva factura del ejercicio.
        later = paid.year > item.issued.year and len(item.issuer) == 13
        if paid.year < item.issued.year or later:
            add(item, "other_year", f"la factura es del {_day(item.issued)} y se pagó el {_day(paid)}")


def _paid_days(item: Xml, context: Context) -> dict[date, Decimal]:
    """Pagos de la factura en contabilidad, por día."""

    row = context.control.get(item.uuid)
    if row is None or row.paid is None:
        return {}
    lines = [(row.paid, row.paid_amount)]
    for key in (item.series + item.folio, item.folio):
        for option in context.payments.get(key.strip().upper(), ()):
            # El folio puede ser de otro proveedor: solo sirve si da lo mismo que el control.
            if row.paid in {day for day, _ in option} and abs(sum(money for _, money in option) - row.paid_amount) <= TOLERANCE:
                lines = option
                break
        else:
            continue
        break
    days: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for day, money in lines:
        days[day] += money
    return dict(days)


def _pair(said: dict[date, Decimal], booked: dict[date, Decimal], close: bool) -> tuple[list[tuple[date, date | None]], list[date]]:
    """Qué pago de contabilidad corresponde a cada complemento, y los que quedaron sin complemento."""

    pairs: list[tuple[date, date | None]] = [(day, day) for day in said if day in booked]
    left = [day for day in booked if day not in said]
    waiting = sorted(day for day in said if day not in booked)
    for exact in (True, False):  # primero los del mismo importe
        for day in list(waiting):
            options = [other for other in left if not exact or abs(booked[other] - said[day]) <= TOLERANCE]
            if options:
                other = min(options, key=lambda one: abs(one - day))
                pairs.append((day, other))
                left.remove(other)
                waiting.remove(day)
    # Contabilidad puede registrar junto lo que el proveedor separó en varios días.
    pairs += [(day, min(booked, key=lambda one: abs(one - day)) if close else None) for day in waiting]
    return sorted(pairs), left


def _registered(mine: list[Xml], by_uuid: dict[str, Xml], context: Context, repeated: set[str], add) -> None:
    """Fecha e importe de los complementos contra el pago registrado en contabilidad."""

    booked_days = [row.paid for row in context.control.values() if row.paid]
    if not booked_days:
        return
    first, last = min(booked_days), max(booked_days)
    said: dict[str, dict[date, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    sources: dict[tuple[str, date], list[Xml]] = defaultdict(list)
    for item in mine:
        for payment in item.payments:
            for document, money in payment.documents:
                said[document][payment.day] += money
                if item not in sources[document, payment.day]:
                    sources[document, payment.day].append(item)

    details: dict[tuple[str, str], list[str]] = defaultdict(list)
    lines: dict[str, list[tuple[bool, str]]] = defaultdict(list)
    for uuid, days in said.items():
        invoice, row = by_uuid.get(uuid), context.control.get(uuid)
        if invoice is None or row is None or invoice.method != "PPD" or uuid in context.cancelled:
            continue
        name = invoice.series + invoice.folio or uuid[:8]
        booked = _paid_days(invoice, context)
        total, paid = sum(days.values()), sum(booked.values())
        known = invoice.currency == "MXN" and bool(paid)
        close = not known or abs(total - paid) <= TOLERANCE
        twice = known and paid > invoice.total * Decimal("1.01") + TOLERANCE
        if twice:
            booked_text = _join([f"{money:,.2f} el {_day(day)}" for day, money in sorted(booked.items())])
            add(invoice, "pay_twice", f"la factura es de {invoice.total:,.2f} y con el folio {name} se registró {booked_text}")
        pairs, left = _pair(days, booked, close and bool(booked))
        for day, other in pairs:
            key, detail = "", ""
            # Con varios complementos el importe es la suma: sin decir cuáles son, parece que uno está mal.
            several = sorted(sources[uuid, day], key=lambda one: one.issued or date.min)
            who = f"complementos {_join([_folio(one) for one in several])}" if len(several) > 1 else "complemento"
            if other is None:
                if first <= day <= last:
                    key, detail = "pay_missing", f"factura {name}, pago del {_day(day)} por {days[day]:,.2f}"
            else:
                if day != other:
                    key = "pay_date" if (day.year, day.month) == (other.year, other.month) else "pay_month"
                    apart = abs((day - other).days)
                    detail = (f"el complemento dice {_day(day)} y contabilidad {_day(other)}, {apart} día{'s' if apart > 1 else ''} "
                              f"{'antes' if other < day else 'después'}")
                if uuid not in repeated and not close and not twice and abs(days[day] - booked[other]) > TOLERANCE:
                    for source in sources[uuid, day]:
                        details[source.uuid, "pay_amount"].append(
                            f"factura {name}, {who} por {days[day]:,.2f} y contabilidad por {booked[other]:,.2f}, "
                            f"diferencia de {abs(days[day] - booked[other]):,.2f}")
            books = f"{_day(other)} por {booked[other]:,.2f}" if other else "sin pago registrado"
            line = f"{who}, {_day(day)} por {days[day]:,.2f} en total" if len(several) > 1 else f"{who} {_day(day)} por {days[day]:,.2f}"
            text = f"Factura {name}: {line}; contabilidad {books}."
            for source in sources[uuid, day]:
                if key:
                    details[source.uuid, key].append(detail)
                lines[source.uuid].append((not key, text))
            lines[uuid].append((not key, text))
        for day in left:
            if not close and not twice and paid > total and context.today > complement_limit(day):
                add(invoice, "no_complement", f"falta el del pago del {_day(day)} por {booked[day]:,.2f}")
    for (uuid, key), texts in details.items():
        texts = list(dict.fromkeys(texts))
        add(by_uuid[uuid], key, "; ".join(texts[:2]) + (f" y {len(texts) - 2} más" if len(texts) > 2 else ""))
    context.compared = {uuid: [text for _, text in sorted(found, key=lambda one: one[0])] for uuid, found in lines.items()}


def _complement(item: Xml, by_uuid: dict[str, Xml], add) -> None:
    for payment in item.payments:
        if payment.form == "01" and payment.amount > CASH_LIMIT:
            add(item, "cash_complement", f"{payment.amount:,.2f} con forma de pago 01, efectivo, el {_day(payment.day)}")
        if payment.form == "99":
            add(item, "complement_99", f"el pago del {_day(payment.day)} por {payment.amount:,.2f} no dice cómo se pagó")
        if item.issued and item.issued > complement_limit(payment.day):
            add(item, "late_complement", f"se emitió el {_day(item.issued)}; el pago fue del {_day(payment.day)} y el límite era el {_day(complement_limit(payment.day))}")
        for document, _ in payment.documents:
            invoice = by_uuid.get(document)
            if invoice is not None and invoice.method == "PUE":
                add(item, "pue_complement", f"la factura {_folio(invoice)} del {_day(invoice.issued)} es PUE, ya se dio por pagada al emitirse")


def _taxes(item: Xml, add) -> None:
    total = item.base + item.transferred - item.withheld + item.local_taxes
    if abs(total - item.total) > TOLERANCE:
        add(item, "total", f"suma {total:,.2f} y dice {item.total:,.2f}")
    for factor, rate, base, amount in item.vat:
        if factor != "Tasa":
            continue
        if diot._rate_key(rate) is None:
            add(item, "vat_rate", f"{rate:.2%}")
        elif abs(base * rate - amount) > TOLERANCE:
            add(item, "vat_math", f"debía ser {_cents(base * rate):,.2f} y dice {amount:,.2f}")
        elif diot._rate_key(rate) == "8":
            add(item, "vat_border")


def _concept(item: Xml, matches) -> str:
    """El concepto que originó la alerta, con su clave."""

    for key, text, _ in item.concepts:
        if matches(key, resico.plain(text)):
            text = " ".join(text.split())
            return f"concepto «{text[:60]}{'…' if len(text) > 60 else ''}», clave {key}"
    return ""


def _withholdings(item: Xml, add) -> None:
    person, vat, service = len(item.issuer) == 13, item.vat_total, any(key.startswith(SERVICES) for key, _, _ in item.concepts)
    ten = _cents(item.base * Decimal("0.1"))
    if person and item.issuer_regime in ("606", "612"):
        if not item.isr_withheld:
            if item.issuer_regime == "606":
                add(item, "rent", f"no trae ISR retenido; debía ser {ten:,.2f}, el 10% de {item.base:,.2f}")
            elif service:
                add(item, "fees", f"{_concept(item, lambda key, _: key.startswith(SERVICES))}; no trae ISR retenido y el 10% sería {ten:,.2f}")
        else:
            taxed = sum((line[2] for line in item.vat if line[3]), ZERO)
            if taxed and abs(item.isr_withheld - taxed / 10) > max(TOLERANCE, taxed / 500):
                add(item, "isr_rate", f"retuvo {item.isr_withheld:,.2f}, el 10% es {_cents(taxed / 10):,.2f}")
            if vat and abs(item.vat_withheld - vat * 2 / 3) > max(TOLERANCE, vat / 100):
                add(item, "vat_two_thirds", f"retuvo {item.vat_withheld:,.2f}, debía ser {_cents(vat * 2 / 3):,.2f}")
    if not vat or item.vat_withheld:
        return
    if person and item.issuer_regime == "626" and service:
        add(item, "vat_services", f"{_concept(item, lambda key, _: key.startswith(SERVICES))}; trae IVA de {vat:,.2f} y ninguna retención, serían {_cents(vat * 2 / 3):,.2f}")
    words = [(key, resico.plain(text), amount) for key, text, amount in item.concepts]
    if person and any(COMMISSION.search(text) for _, text, _ in words):
        add(item, "commission", f"{_concept(item, lambda _, text: COMMISSION.search(text))}; trae IVA de {vat:,.2f} y ninguna retención, serían {_cents(vat * 2 / 3):,.2f}")
    freight = sum((amount for key, _, amount in words if key.startswith(FREIGHT)), ZERO)
    if freight:
        add(item, "freight", f"{_concept(item, lambda key, _: key.startswith(FREIGHT))}; no trae la retención, serían {_cents(freight * Decimal('0.04')):,.2f}")
    # La clave 76 es la recolección de basura: un servicio, no la compra del desperdicio.
    if any(SCRAP.search(text) and not key.startswith("76") for key, text, _ in words):
        add(item, "scrap", f"{_concept(item, lambda key, text: SCRAP.search(text) and not key.startswith('76'))}; trae IVA de {vat:,.2f} y ninguna retención")

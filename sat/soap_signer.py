"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/soap_signer.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Construye y firma los sobres SOAP del web service de descarga masiva
    del SAT (versión 1.5).

    - Autenticación: WS-Security, firma del Timestamp (Reference "#_0").
    - Solicitud, verificación y descarga: firma XML-DSig dentro del nodo
      de la petición (Reference ""), con certificado en KeyInfo/X509Data.

    Todo se arma con lxml para que el XML sea válido y la canonicalización
    (C14N exclusiva) sea la misma que se firma.
===============================================================================
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from lxml import etree

from sat.fiel import Fiel

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
WSU_NS = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-wssecurity-utility-1.0.xsd"
)
WSSE_NS = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-wssecurity-secext-1.0.xsd"
)
DSIG_NS = "http://www.w3.org/2000/09/xmldsig#"
DES_NS = "http://DescargaMasivaTerceros.sat.gob.mx"
AUTH_NS = "http://DescargaMasivaTerceros.gob.mx"

WSS_X509 = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-x509-token-profile-1.0#X509v3"
)
WSS_BASE64 = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-soap-message-security-1.0#Base64Binary"
)
EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
RSA_SHA1 = "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
SHA1 = "http://www.w3.org/2000/09/xmldsig#sha1"

TOKEN_LIFETIME = timedelta(minutes=5)


def _q(namespace: str, name: str) -> str:
    return f"{{{namespace}}}{name}"


def canonicalize(element: etree._Element) -> bytes:
    """C14N exclusiva, sin comentarios."""

    return etree.tostring(
        element,
        method="c14n",
        exclusive=True,
        with_comments=False,
    )


def sha1_base64(data: bytes) -> str:
    return base64.b64encode(hashlib.sha1(data).digest()).decode("ascii")


def _to_text(envelope: etree._Element) -> str:
    return etree.tostring(envelope, encoding="unicode")


class SoapSigner:
    """Arma los sobres SOAP firmados con la e.firma."""

    def __init__(self, fiel: Fiel) -> None:
        self._fiel = fiel

    @property
    def fiel(self) -> Fiel:
        return self._fiel

    # ------------------------------------------------------------------
    # Autenticación
    # ------------------------------------------------------------------

    def authentication(
        self,
        created: datetime | None = None,
        token_id: str | None = None,
    ) -> str:
        """Sobre SOAP de Autentica (WS-Security)."""

        created = (created or datetime.now(timezone.utc)).astimezone(
            timezone.utc
        )
        expires = created + TOKEN_LIFETIME
        token_id = token_id or f"uuid-{uuid.uuid4()}-1"

        envelope = etree.Element(
            _q(SOAP_NS, "Envelope"),
            nsmap={"s": SOAP_NS, "u": WSU_NS},
        )
        header = etree.SubElement(envelope, _q(SOAP_NS, "Header"))

        security = etree.SubElement(
            header,
            _q(WSSE_NS, "Security"),
            nsmap={"o": WSSE_NS},
        )
        security.set(_q(SOAP_NS, "mustUnderstand"), "1")

        timestamp = etree.SubElement(security, _q(WSU_NS, "Timestamp"))
        timestamp.set(_q(WSU_NS, "Id"), "_0")
        etree.SubElement(
            timestamp, _q(WSU_NS, "Created")
        ).text = self._format_utc(created)
        etree.SubElement(
            timestamp, _q(WSU_NS, "Expires")
        ).text = self._format_utc(expires)

        token = etree.SubElement(
            security, _q(WSSE_NS, "BinarySecurityToken")
        )
        token.set(_q(WSU_NS, "Id"), token_id)
        token.set("ValueType", WSS_X509)
        token.set("EncodingType", WSS_BASE64)
        token.text = self._fiel.certificate_base64()

        signature = self._append_signature(
            parent=security,
            reference_uri="#_0",
            digest=sha1_base64(canonicalize(timestamp)),
        )

        key_info = etree.SubElement(signature, _q(DSIG_NS, "KeyInfo"))
        reference_parent = etree.SubElement(
            key_info, _q(WSSE_NS, "SecurityTokenReference")
        )
        reference = etree.SubElement(
            reference_parent, _q(WSSE_NS, "Reference")
        )
        reference.set("ValueType", WSS_X509)
        reference.set("URI", f"#{token_id}")

        body = etree.SubElement(envelope, _q(SOAP_NS, "Body"))
        etree.SubElement(body, _q(AUTH_NS, "Autentica"), nsmap={None: AUTH_NS})

        return _to_text(envelope)

    # ------------------------------------------------------------------
    # Peticiones firmadas (solicitud, verificación, descarga)
    # ------------------------------------------------------------------

    def signed_request(
        self,
        operation: str,
        node: str,
        attributes: dict[str, str],
        lists: dict[str, tuple[str, list[str]]] | None = None,
    ) -> str:
        """
        Sobre SOAP con la petición firmada.

        operation : elemento dentro de Body (p. ej. SolicitaDescargaEmitidos)
        node      : nodo con los datos (solicitud, peticionDescarga)
        attributes: atributos del nodo; los vacíos se omiten
        lists     : listas hijas, p. ej.
                    {"RfcReceptores": ("RfcReceptor", ["AAA010101AAA"])}
        """

        envelope = etree.Element(
            _q(SOAP_NS, "Envelope"),
            nsmap={"s": SOAP_NS, "des": DES_NS},
        )
        etree.SubElement(envelope, _q(SOAP_NS, "Header"))
        body = etree.SubElement(envelope, _q(SOAP_NS, "Body"))

        operation_element = etree.SubElement(body, _q(DES_NS, operation))
        data = etree.SubElement(operation_element, _q(DES_NS, node))

        for name in sorted(attributes):
            value = (attributes[name] or "").strip()
            if value:
                data.set(name, value)

        for container, (item_name, values) in (lists or {}).items():
            if not values:
                continue
            container_element = etree.SubElement(data, _q(DES_NS, container))
            for value in values:
                etree.SubElement(
                    container_element, _q(DES_NS, item_name)
                ).text = value

        signature = self._append_signature(
            parent=data,
            reference_uri="",
            digest=sha1_base64(canonicalize(operation_element)),
        )

        key_info = etree.SubElement(signature, _q(DSIG_NS, "KeyInfo"))
        x509_data = etree.SubElement(key_info, _q(DSIG_NS, "X509Data"))
        issuer_serial = etree.SubElement(
            x509_data, _q(DSIG_NS, "X509IssuerSerial")
        )
        etree.SubElement(
            issuer_serial, _q(DSIG_NS, "X509IssuerName")
        ).text = self._fiel.issuer_name()
        etree.SubElement(
            issuer_serial, _q(DSIG_NS, "X509SerialNumber")
        ).text = self._fiel.serial_number()
        etree.SubElement(
            x509_data, _q(DSIG_NS, "X509Certificate")
        ).text = self._fiel.certificate_base64()

        return _to_text(envelope)

    # ------------------------------------------------------------------
    # Internos
    # ------------------------------------------------------------------

    def _append_signature(
        self,
        parent: etree._Element,
        reference_uri: str,
        digest: str,
    ) -> etree._Element:
        """Agrega <Signature> con SignedInfo y SignatureValue."""

        signature = etree.SubElement(
            parent,
            _q(DSIG_NS, "Signature"),
            nsmap={None: DSIG_NS},
        )
        signed_info = etree.SubElement(signature, _q(DSIG_NS, "SignedInfo"))

        etree.SubElement(
            signed_info, _q(DSIG_NS, "CanonicalizationMethod")
        ).set("Algorithm", EXC_C14N)
        etree.SubElement(
            signed_info, _q(DSIG_NS, "SignatureMethod")
        ).set("Algorithm", RSA_SHA1)

        reference = etree.SubElement(signed_info, _q(DSIG_NS, "Reference"))
        reference.set("URI", reference_uri)
        transforms = etree.SubElement(reference, _q(DSIG_NS, "Transforms"))
        etree.SubElement(
            transforms, _q(DSIG_NS, "Transform")
        ).set("Algorithm", EXC_C14N)
        etree.SubElement(
            reference, _q(DSIG_NS, "DigestMethod")
        ).set("Algorithm", SHA1)
        etree.SubElement(reference, _q(DSIG_NS, "DigestValue")).text = digest

        etree.SubElement(
            signature, _q(DSIG_NS, "SignatureValue")
        ).text = self._fiel.sign_sha1(canonicalize(signed_info))

        return signature

    @staticmethod
    def _format_utc(moment: datetime) -> str:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.") + (
            f"{moment.microsecond // 1000:03d}Z"
        )

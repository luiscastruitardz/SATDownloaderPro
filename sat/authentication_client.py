"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_client.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html import escape

from shared.constants import Constants
from sat.soap_client import SoapClient


class AuthenticationClient:
    """Cliente SOAP para autenticación WS-Security con el SAT."""

    SOAP_ENV = "http://schemas.xmlsoap.org/soap/envelope/"
    WSSE = (
        "http://docs.oasis-open.org/wss/2004/01/"
        "oasis-200401-wss-wssecurity-secext-1.0.xsd"
    )
    WSU = (
        "http://docs.oasis-open.org/wss/2004/01/"
        "oasis-200401-wss-wssecurity-utility-1.0.xsd"
    )
    WSS_X509 = (
        "http://docs.oasis-open.org/wss/2004/01/"
        "oasis-200401-wss-x509-token-profile-1.0#X509v3"
    )
    WSS_BASE64 = (
        "http://docs.oasis-open.org/wss/2004/01/"
        "oasis-200401-wss-soap-message-security-1.0#Base64Binary"
    )
    XMLDSIG = "http://www.w3.org/2000/09/xmldsig#"
    C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
    RSA_SHA1 = "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
    SHA1 = "http://www.w3.org/2000/09/xmldsig#sha1"

    ACTION = (
        "http://DescargaMasivaTerceros.gob.mx/"
        "IAutenticacion/Autentica"
    )

    def __init__(self) -> None:
        self._client = SoapClient()

    def endpoint(self) -> str:
        """Devuelve el endpoint de autenticación del SAT."""
        return (
            f"{Constants.SAT_BASE_URL}"
            "/Autenticacion/Autenticacion.svc"
        )

    def build_envelope(
        self,
        certificate_base64: str,
        signature_base64: str,
        digest_base64: str,
        token_id: str,
        timestamp_id: str = "_0",
        created: datetime | None = None,
    ) -> str:
        """
        Construye la petición SOAP de autenticación WS-Security.
        """

        if created is None:
            created = datetime.now(timezone.utc)

        expires = created + timedelta(minutes=5)

        created_text = created.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        expires_text = expires.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        certificate_base64 = escape(certificate_base64)
        signature_base64 = escape(signature_base64)
        digest_base64 = escape(digest_base64)
        token_id = escape(token_id)
        timestamp_id = escape(timestamp_id)

        return f"""<?xml version="1.0" encoding="utf-8"?>
<s:Envelope
    xmlns:s="{self.SOAP_ENV}"
    xmlns:u="{self.WSU}">
    <s:Header>
        <o:Security
            s:mustUnderstand="1"
            xmlns:o="{self.WSSE}">
            <u:Timestamp u:Id="{timestamp_id}">
                <u:Created>{created_text}</u:Created>
                <u:Expires>{expires_text}</u:Expires>
            </u:Timestamp>

            <o:BinarySecurityToken
                u:Id="{token_id}"
                ValueType="{self.WSS_X509}"
                EncodingType="{self.WSS_BASE64}">
                {certificate_base64}
            </o:BinarySecurityToken>

            <Signature
                xmlns="{self.XMLDSIG}">
                <SignedInfo>
                    <CanonicalizationMethod
                        Algorithm="{self.C14N}" />
                    <SignatureMethod
                        Algorithm="{self.RSA_SHA1}" />
                    <Reference URI="#{timestamp_id}">
                        <Transforms>
                            <Transform
                                Algorithm="{self.C14N}" />
                        </Transforms>
                        <DigestMethod
                            Algorithm="{self.SHA1}" />
                        <DigestValue>{digest_base64}</DigestValue>
                    </Reference>
                </SignedInfo>

                <SignatureValue>
                    {signature_base64}
                </SignatureValue>

                <KeyInfo>
                    <o:SecurityTokenReference>
                        <o:Reference
                            ValueType="{self.WSS_X509}"
                            URI="#{token_id}" />
                    </o:SecurityTokenReference>
                </KeyInfo>
            </Signature>
        </o:Security>

        <To
            s:mustUnderstand="1"
            xmlns="http://schemas.microsoft.com/ws/2005/05/addressing/none">
            {self.endpoint()}
        </To>

        <Action
            s:mustUnderstand="1"
            xmlns="http://schemas.microsoft.com/ws/2005/05/addressing/none">
            {self.ACTION}
        </Action>
    </s:Header>

    <s:Body>
        <Autentica
            xmlns="http://DescargaMasivaTerceros.gob.mx" />
    </s:Body>
</s:Envelope>"""

    def client(self) -> SoapClient:
        """Devuelve el cliente SOAP."""
        return self._client
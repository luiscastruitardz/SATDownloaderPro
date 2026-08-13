"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/soap_authenticator.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import base64
from html import escape

from sat.authentication import SigningKey
from sat.authentication_client import AuthenticationClient
from sat.signature_manager import SignatureManager


class SoapAuthenticator:
    """Prepara la autenticación SOAP firmada del SAT."""

    def __init__(self) -> None:
        self._client = AuthenticationClient()
        self._signature = SignatureManager()

    def build_request(
        self,
        certificate_der: bytes,
        signing_key: SigningKey,
        timestamp_xml: bytes,
    ) -> str:
        """Construye una solicitud SOAP firmada."""

        certificate_base64 = base64.b64encode(
            certificate_der
        ).decode("ascii")

        digest_base64 = self._signature.digest(
            timestamp_xml
        )

        signature_base64 = self._signature.sign(
            signing_key,
            timestamp_xml,
        )

        return self._client.build_envelope(
            certificate_base64=escape(certificate_base64),
            signature_base64=escape(signature_base64),
            digest_base64=escape(digest_base64),
            token_id="SecurityToken-1",
            timestamp_id="Timestamp-1",
        )
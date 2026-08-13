"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_flow.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from pathlib import Path

from sat.authentication import AuthenticationManager, SigningKey
from sat.authentication_client import AuthenticationClient
from sat.signature_manager import SignatureManager


class AuthenticationFlow:
    """Coordina certificado, llave, firma y SOAP."""

    def __init__(self) -> None:
        self.authentication = AuthenticationManager()
        self.client = AuthenticationClient()
        self.signature = SignatureManager()

    def load_certificate(
        self,
        certificate_path: str | Path,
    ):
        return self.authentication.load_certificate(
            certificate_path
        )

    def load_private_key(
        self,
        key_path: str | Path,
        password: str,
    ) -> SigningKey:
        return self.authentication.load_private_key(
            key_path,
            password,
        )

    def build_digest(
        self,
        timestamp_xml: bytes,
    ) -> str:
        return self.signature.digest(timestamp_xml)

    def build_signature(
        self,
        signing_key: SigningKey,
        timestamp_xml: bytes,
    ) -> str:
        return self.signature.sign(
            signing_key,
            timestamp_xml,
        )
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_service.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.soap_authenticator import SoapAuthenticator


class AuthenticationService:
    """Servicio de autenticación con el SAT."""

    def __init__(self) -> None:
        self._authenticator = SoapAuthenticator()

    def prepare(
        self,
        certificate_der: bytes,
        signing_key,
        timestamp_xml: bytes,
    ) -> str:
        """Prepara la petición SOAP autenticada."""

        return self._authenticator.build_request(
            certificate_der,
            signing_key,
            timestamp_xml,
        )
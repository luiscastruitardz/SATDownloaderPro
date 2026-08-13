"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_service.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.authentication_response import (
    AuthenticationResponse,
    AuthenticationResponseParser,
)
from sat.soap_authenticator import SoapAuthenticator


class AuthenticationService:
    """Servicio de autenticación con el SAT."""

    def __init__(self) -> None:
        self._authenticator = SoapAuthenticator()
        self._parser = AuthenticationResponseParser()

    def parse_response(
        self,
        xml_response: str,
    ) -> AuthenticationResponse:
        """Procesa la respuesta SOAP del SAT."""

        return self._parser.parse(xml_response)

    def authenticator(self) -> SoapAuthenticator:
        """Devuelve el componente encargado de preparar la autenticación."""

        return self._authenticator
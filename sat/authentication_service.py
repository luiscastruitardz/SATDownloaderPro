"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_service.py
Versión    : 2.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.authentication_client import AuthenticationClient
from sat.authentication_response import (
    AuthenticationResponse,
    AuthenticationResponseParser,
)
from sat.fiel import Fiel


class AuthenticationService:
    """Obtiene el token del SAT firmando con la e.firma."""

    def __init__(self) -> None:
        self._client = AuthenticationClient()
        self._parser = AuthenticationResponseParser()

    def configure(self, fiel: Fiel) -> None:
        self._client.configure(fiel)

    def build_request(self) -> str:
        """Sobre SOAP firmado de Autentica."""

        return self._client.build_envelope()

    def send_request(self) -> str:
        return self._client.send(self.build_request())

    def parse_response(
        self,
        xml_response: str,
    ) -> AuthenticationResponse:
        """Procesa la respuesta SOAP del SAT."""

        return self._parser.parse(xml_response)

    def authenticate(self) -> AuthenticationResponse:
        """Envía la autenticación y devuelve el resultado con el token."""

        return self.parse_response(self.send_request())

    def endpoint(self) -> str:
        return self._client.endpoint()

"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/sat_authentication.py
Versión    : 1.0.1
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.authentication_flow import AuthenticationFlow
from sat.authentication_response import AuthenticationResponse
from sat.authentication_service import AuthenticationService
from sat.authentication_transport import AuthenticationTransport
from sat.token_manager import TokenManager


class SatAuthentication:
    """Coordina el proceso de autenticación SAT."""

    def __init__(self) -> None:
        self.flow = AuthenticationFlow()
        self.service = AuthenticationService()
        self.transport = AuthenticationTransport()
        self.tokens = TokenManager()

    def process_response(
        self,
        xml_response: str,
    ) -> AuthenticationResponse:
        """Procesa una respuesta SOAP y guarda el token si es válido."""

        result = self.service.parse_response(
            xml_response
        )

        if result.success and result.token:
            self.tokens.set_token(
                result.token
            )

        return result

    def is_authenticated(self) -> bool:
        """Indica si existe un token válido."""

        return self.tokens.is_valid()
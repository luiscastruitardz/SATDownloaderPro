"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_response.py
Versión    : 2.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sat import soap_xml


@dataclass(slots=True)
class AuthenticationResponse:
    """Resultado procesado de la autenticación SAT."""

    success: bool
    token: str = ""
    message: str = ""
    expires_at: datetime | None = None


class AuthenticationResponseParser:
    """Procesa la respuesta de Autentica: <AutenticaResult>TOKEN</...>."""

    def parse(self, xml_response: str) -> AuthenticationResponse:
        if not xml_response or not xml_response.strip():
            return AuthenticationResponse(success=False, message="Respuesta SOAP vacía.")

        root = soap_xml.parse(xml_response)

        if root is None:
            return AuthenticationResponse(success=False, message="Respuesta SOAP inválida.")

        tokens = soap_xml.find_values(root, "AutenticaResult") or soap_xml.find_values(
            root, "Token"
        )

        if not tokens:
            fault = soap_xml.fault_message(xml_response)
            return AuthenticationResponse(
                success=False,
                message=fault or "No se encontró el token de autenticación.",
            )

        return AuthenticationResponse(
            success=True,
            token=tokens[0],
            message="Autenticación correcta.",
            expires_at=self._expires(soap_xml.find_values(root, "Expires")),
        )

    @staticmethod
    def _expires(values: list[str]) -> datetime | None:
        if not values:
            return None

        try:
            return datetime.fromisoformat(values[0].replace("Z", "+00:00"))
        except ValueError:
            return None

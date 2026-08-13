"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_response.py
Versión    : 1.0.1
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape


@dataclass(slots=True)
class AuthenticationResponse:
    """Resultado procesado de la autenticación SAT."""

    success: bool
    token: str = ""
    message: str = ""


class AuthenticationResponseParser:
    """Procesa la respuesta XML del servicio de autenticación SAT."""

    def parse(self, xml_response: str) -> AuthenticationResponse:
        """Extrae el token de una respuesta SOAP."""

        if not xml_response.strip():
            return AuthenticationResponse(
                success=False,
                message="Respuesta SOAP vacía.",
            )

        if not self._looks_like_xml(xml_response):
            return AuthenticationResponse(
                success=False,
                message="Respuesta SOAP inválida.",
            )

        token = self._find_token(xml_response)

        if token is None:
            return AuthenticationResponse(
                success=False,
                message="No se encontró el token de autenticación.",
            )

        token = unescape(token.strip())

        if not token:
            return AuthenticationResponse(
                success=False,
                message="El token de autenticación está vacío.",
            )

        return AuthenticationResponse(
            success=True,
            token=token,
            message="Autenticación correcta.",
        )

    def _looks_like_xml(self, xml_response: str) -> bool:
        """Realiza una validación básica de estructura XML."""

        value = xml_response.strip()

        if not value.startswith("<"):
            return False

        if not value.endswith(">"):
            return False

        if "<" not in value or ">" not in value:
            return False

        return True

    def _find_token(self, xml_response: str) -> str | None:
        """Busca AutenticaResult o Token dentro de la respuesta."""

        patterns = (
            r"<(?:[\w.-]+:)?AutenticaResult\b[^>]*>(.*?)</(?:[\w.-]+:)?AutenticaResult>",
            r"<(?:[\w.-]+:)?Token\b[^>]*>(.*?)</(?:[\w.-]+:)?Token>",
        )

        for pattern in patterns:
            match = re.search(
                pattern,
                xml_response,
                flags=re.IGNORECASE | re.DOTALL,
            )

            if match:
                return match.group(1)

        return None
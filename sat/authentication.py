"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class AuthenticationResult:
    """Resultado de autenticación."""

    success: bool
    token: str = ""
    message: str = ""


class AuthenticationManager:
    """Administrador de autenticación SAT."""

    def login(
        self,
        rfc: str,
        password: str,
    ) -> AuthenticationResult:

        if not rfc.strip():
            return AuthenticationResult(
                False,
                message="RFC obligatorio.",
            )

        if not password.strip():
            return AuthenticationResult(
                False,
                message="Contraseña obligatoria.",
            )

        return AuthenticationResult(
            True,
            token="TOKEN-DEMO",
            message="Autenticación correcta.",
        )
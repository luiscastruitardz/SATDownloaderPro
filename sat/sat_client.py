"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/sat_client.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.authentication_service import AuthenticationService
from sat.token_manager import TokenManager


class SatClient:
    """Punto de entrada para las operaciones con el SAT."""

    def __init__(self) -> None:
        self.authentication = AuthenticationService()
        self.tokens = TokenManager()
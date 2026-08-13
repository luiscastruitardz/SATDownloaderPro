"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/sat_client.py
Versión    : 1.2.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.authentication_service import AuthenticationService
from sat.download_service import SatDownloadService
from sat.request_service import SatRequestService
from sat.token_manager import TokenManager
from sat.verify_service import SatVerifyService


class SatClient:
    """Punto de entrada principal para las operaciones con el SAT."""

    def __init__(self) -> None:
        self.authentication = AuthenticationService()
        self.tokens = TokenManager()
        self.requests = SatRequestService()
        self.verify = SatVerifyService()
        self.downloads = SatDownloadService()

    def is_authenticated(self) -> bool:
        """Indica si existe un token SAT vigente."""
        return self.tokens.is_valid()
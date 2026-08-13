"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_service.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.verify_manager import VerifyManager, VerifyResult


class SatVerifyService:
    """Servicio para consultar el estado de solicitudes SAT."""

    def __init__(self) -> None:
        self._manager = VerifyManager()

    def verify(self, request_id: str) -> VerifyResult:
        return self._manager.verify(request_id)
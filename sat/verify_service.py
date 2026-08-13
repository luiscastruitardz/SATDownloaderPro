"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_service.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.verify_client import VerifyClient


class SatVerifyService:
    """Servicio para construir consultas de estado al SAT."""

    def __init__(self) -> None:
        self._client = VerifyClient()

    def build_request(self, request_id: str) -> str:
        return self._client.build_request(request_id)
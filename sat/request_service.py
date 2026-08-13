"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_service.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.request_manager import DownloadParameters, RequestManager


class SatRequestService:
    """Servicio para crear solicitudes de descarga ante el SAT."""

    def __init__(self) -> None:
        self._manager = RequestManager()

    def create(
        self,
        parameters: DownloadParameters,
    ) -> str:
        return self._manager.create_request(parameters)
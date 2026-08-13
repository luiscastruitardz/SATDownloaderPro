"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_service.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.request_client import RequestClient
from sat.request_manager import DownloadParameters


class SatRequestService:
    """Servicio para preparar solicitudes de descarga SAT."""

    def __init__(self) -> None:
        self._client = RequestClient()

    def build_request(
        self,
        parameters: DownloadParameters,
    ) -> str:
        return self._client.build_request(parameters)
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_service.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.download_client import DownloadClient
from sat.download_manager import DownloadManager, DownloadResult


class SatDownloadService:
    """Servicio para preparar y administrar descargas SAT."""

    def __init__(self) -> None:
        self._client = DownloadClient()
        self._manager = DownloadManager()

    def build_request(self, package_id: str) -> str:
        return self._client.build_request(package_id)

    def download(self, package_id: str) -> DownloadResult:
        return self._manager.download(package_id)
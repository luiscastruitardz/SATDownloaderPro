"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_service.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.download_manager import DownloadManager, DownloadResult


class SatDownloadService:
    """Servicio para descargar paquetes del SAT."""

    def __init__(self) -> None:
        self._manager = DownloadManager()

    def download(self, package_id: str) -> DownloadResult:
        return self._manager.download(package_id)
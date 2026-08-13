"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_service.py
Versión    : 1.2.0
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

    def build_request(
        self,
        package_id: str,
    ) -> str:
        """Construye la solicitud SOAP de descarga."""

        return self._client.build_request(
            package_id
        )

    def send_request(
        self,
        package_id: str,
        token: str,
    ) -> str:
        """Envía una solicitud de descarga al SAT."""

        return self._client.send(
            package_id=package_id,
            token=token,
        )

    def endpoint(self) -> str:
        """Devuelve el endpoint de descarga."""

        return self._client.endpoint()

    def download(
        self,
        package_id: str,
    ) -> DownloadResult:
        """Administra el resultado local de la descarga."""

        return self._manager.download(
            package_id
        )
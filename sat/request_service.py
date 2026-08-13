"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_service.py
Versión    : 1.3.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.request_client import RequestClient
from sat.request_manager import DownloadParameters, RequestManager


class SatRequestService:
    """Servicio para preparar solicitudes de descarga al SAT."""

    def __init__(self) -> None:
        self._client = RequestClient()
        self._manager = RequestManager()

    def create_request(
        self,
        parameters: DownloadParameters,
    ) -> DownloadParameters:
        """Valida y prepara los parámetros de solicitud."""

        return self._manager.create_request(parameters)

    def build_request(
        self,
        parameters: DownloadParameters,
    ) -> str:
        """Valida los parámetros y construye el SOAP."""

        validated = self.create_request(parameters)

        return self._client.build_request(validated)

    def build_headers(
        self,
        token: str,
    ) -> dict[str, str]:
        """Construye los encabezados de autenticación."""

        return self._client.build_headers(token)

    def endpoint(self) -> str:
        """Devuelve el endpoint de solicitudes."""

        return self._client.endpoint()
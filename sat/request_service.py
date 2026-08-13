"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_service.py
Versión    : 1.2.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.request_client import RequestClient
from sat.request_manager import DownloadParameters


class SatRequestService:
    """Servicio para enviar solicitudes de descarga al SAT."""

    def __init__(self) -> None:
        self._client = RequestClient()

    def build_request(
        self,
        parameters: DownloadParameters,
    ) -> str:
        """Construye la solicitud SOAP."""

        return self._client.build_request(parameters)

    def build_headers(
        self,
        token: str,
    ) -> dict[str, str]:
        """Construye los encabezados de autenticación."""

        return self._client.build_headers(token)

    def endpoint(self) -> str:
        """Devuelve el endpoint de solicitudes."""

        return self._client.endpoint()
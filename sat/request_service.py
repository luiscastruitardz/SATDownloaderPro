"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_service.py
Versión    : 1.5.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.request_client import RequestClient
from sat.request_manager import DownloadParameters, RequestManager
from sat.request_response import (
    RequestResponse,
    RequestResponseParser,
)


class SatRequestService:
    """Servicio para preparar, enviar y procesar solicitudes SAT."""

    def __init__(self) -> None:
        self._client = RequestClient()
        self._manager = RequestManager()
        self._parser = RequestResponseParser()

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

    def send_request(
        self,
        parameters: DownloadParameters,
        token: str,
    ) -> str:
        """Construye y envía una solicitud al SAT."""

        envelope = self.build_request(parameters)

        return self._client.send(
            envelope=envelope,
            token=token,
        )

    def parse_response(
        self,
        xml_response: str,
    ) -> RequestResponse:
        """Procesa la respuesta SOAP de SolicitaDescarga."""

        return self._parser.parse(xml_response)

    def build_headers(
        self,
        token: str,
    ) -> dict[str, str]:
        """Construye los encabezados de autenticación."""

        return self._client.build_headers(token)

    def endpoint(self) -> str:
        """Devuelve el endpoint de solicitudes."""

        return self._client.endpoint()
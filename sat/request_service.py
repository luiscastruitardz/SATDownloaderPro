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
from sat.fiel import Fiel
from sat.request_manager import (
    DownloadParameters,
    FolioParameters,
    RequestManager,
)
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

    def configure(self, fiel: Fiel) -> None:
        """Asigna la e.firma con la que se firman las solicitudes."""

        self._client.configure(fiel)

    def create_request(
        self,
        parameters: DownloadParameters | FolioParameters,
    ) -> DownloadParameters | FolioParameters:
        """Valida y prepara los parámetros de solicitud."""

        if isinstance(parameters, FolioParameters):
            return self._manager.validate_folio(parameters)

        return self._manager.create_request(parameters)

    def build_request(
        self,
        parameters: DownloadParameters | FolioParameters,
    ) -> str:
        """Valida los parámetros y construye el SOAP."""

        validated = self.create_request(parameters)

        return self._client.build_request(validated)

    def send_request(
        self,
        parameters: DownloadParameters | FolioParameters,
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
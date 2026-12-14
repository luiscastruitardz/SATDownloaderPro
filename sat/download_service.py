"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_service.py
Versión    : 1.4.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.fiel import Fiel
from sat.download_client import DownloadClient
from sat.download_manager import DownloadManager, DownloadResult
from sat.download_response import (
    DownloadResponse,
    DownloadResponseParser,
)


class SatDownloadService:
    """Servicio para preparar, enviar y procesar descargas SAT."""

    def __init__(self) -> None:
        self._client = DownloadClient()
        self._manager = DownloadManager()
        self._parser = DownloadResponseParser()

    def configure(self, fiel: Fiel) -> None:
        """Asigna la e.firma con la que se firman las peticiones."""

        self._client.configure(fiel)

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

    def parse_response(
        self,
        xml_response: str,
        package_id: str = "",
    ) -> DownloadResponse:
        """Procesa la respuesta SOAP de descarga."""

        return self._parser.parse(
            xml_response,
            package_id,
        )

    def download_response(
        self,
        response: DownloadResponse,
    ) -> DownloadResult:
        """Guarda localmente una respuesta de descarga exitosa."""

        if not response.success:
            raise RuntimeError(
                "No se puede guardar una descarga no exitosa."
            )

        if not response.content:
            raise RuntimeError(
                "La respuesta de descarga no contiene contenido."
            )

        return self._manager.download(
            package_id=response.package_id,
            content=response.content,
        )

    def endpoint(self) -> str:
        """Devuelve el endpoint de descarga."""

        return self._client.endpoint()

    def download(
        self,
        package_id: str,
    ) -> DownloadResult:
        """Administra una descarga local sin contenido SAT."""

        return self._manager.download(
            package_id
        )
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_service.py
Versión    : 1.3.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.fiel import Fiel
from sat.verify_client import VerifyClient
from sat.verify_response import (
    VerifyResponse,
    VerifyResponseParser,
)


class SatVerifyService:
    """Servicio para construir, enviar y procesar consultas al SAT."""

    def __init__(self) -> None:
        self._client = VerifyClient()
        self._parser = VerifyResponseParser()

    def configure(self, fiel: Fiel) -> None:
        """Asigna la e.firma con la que se firman las peticiones."""

        self._client.configure(fiel)

    def build_request(
        self,
        request_id: str,
    ) -> str:
        """Construye la solicitud SOAP de consulta."""

        return self._client.build_request(
            request_id
        )

    def send_request(
        self,
        request_id: str,
        token: str,
    ) -> str:
        """Envía una consulta de estado al SAT."""

        return self._client.send(
            request_id=request_id,
            token=token,
        )

    def parse_response(
        self,
        xml_response: str,
    ) -> VerifyResponse:
        """Procesa la respuesta SOAP de verificación."""

        return self._parser.parse(
            xml_response
        )

    def endpoint(self) -> str:
        """Devuelve el endpoint de verificación."""

        return self._client.endpoint()
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_service.py
Versión    : 1.2.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.verify_client import VerifyClient


class SatVerifyService:
    """Servicio para construir y enviar consultas de estado al SAT."""

    def __init__(self) -> None:
        self._client = VerifyClient()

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

    def endpoint(self) -> str:
        """Devuelve el endpoint de verificación."""

        return self._client.endpoint()
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_client.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.soap_client import SoapClient


class VerifyClient:
    """Cliente SOAP para consultar solicitudes SAT."""

    def __init__(self) -> None:
        self._soap = SoapClient()

    def build_request(self, request_id: str) -> str:
        """Construye la solicitud SOAP de consulta."""

        return f"""<des:VerificaSolicitudDescarga>
    <des:solicitud>
        <des:IdSolicitud>{request_id}</des:IdSolicitud>
    </des:solicitud>
</des:VerificaSolicitudDescarga>"""
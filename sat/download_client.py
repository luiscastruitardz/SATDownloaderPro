"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_client.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.soap_client import SoapClient


class DownloadClient:
    """Cliente SOAP para descargar paquetes del SAT."""

    def __init__(self) -> None:
        self._soap = SoapClient()

    def build_request(self, package_id: str) -> str:
        """Construye la solicitud de descarga."""

        return f"""<des:DescargaMasivaTerceros>
    <des:paquete>{package_id}</des:paquete>
</des:DescargaMasivaTerceros>"""
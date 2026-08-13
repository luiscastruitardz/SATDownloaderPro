"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_client.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.request_xml_builder import RequestXmlBuilder
from sat.soap_client import SoapClient


class RequestClient:
    """Cliente SOAP para enviar solicitudes de descarga al SAT."""

    def __init__(self) -> None:
        self._soap = SoapClient()
        self._xml = RequestXmlBuilder()

    def build_request(self, parameters) -> str:
        """Construye el XML de la solicitud."""
        return self._xml.build(parameters)
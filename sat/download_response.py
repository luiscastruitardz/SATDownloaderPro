"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_response.py
Versión    : 2.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

from sat import soap_xml


@dataclass(slots=True)
class DownloadResponse:
    """Resultado procesado de una descarga SAT."""

    success: bool
    status_code: str = ""
    message: str = ""
    package_id: str = ""
    content: bytes = b""


class DownloadResponseParser:
    """
    Procesa la respuesta de Descargar.

    El estado viene en el encabezado (<h:respuesta CodEstatus Mensaje>) y el
    paquete ZIP en Base64 en <Paquete>.
    """

    def parse(self, xml_response: str, package_id: str = "") -> DownloadResponse:
        if not xml_response or not xml_response.strip():
            return DownloadResponse(
                success=False, package_id=package_id, message="Respuesta SOAP vacía."
            )

        root = soap_xml.parse(xml_response)

        if root is None:
            return DownloadResponse(
                success=False, package_id=package_id, message="Respuesta SOAP inválida."
            )

        status_code = soap_xml.find_value(root, "CodEstatus")
        packages = soap_xml.find_values(root, "Paquete")
        content = self._decode(packages[0] if packages else "")

        return DownloadResponse(
            success=status_code == "5000" and bool(content),
            status_code=status_code,
            message=soap_xml.find_value(root, "Mensaje"),
            package_id=package_id,
            content=content,
        )

    @staticmethod
    def _decode(value: str) -> bytes:
        if not value:
            return b""

        try:
            return base64.b64decode("".join(value.split()), validate=True)
        except (ValueError, binascii.Error):
            return b""

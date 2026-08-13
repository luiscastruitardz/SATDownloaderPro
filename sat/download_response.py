"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_response.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from html import unescape


@dataclass(slots=True)
class DownloadResponse:
    """Resultado procesado de una descarga SAT."""

    success: bool
    status_code: str = ""
    message: str = ""
    package_id: str = ""
    content: bytes = b""


class DownloadResponseParser:
    """Procesa la respuesta SOAP de DescargaMasivaTerceros."""

    def parse(
        self,
        xml_response: str,
        package_id: str = "",
    ) -> DownloadResponse:
        """Extrae y decodifica el contenido del paquete."""

        if not xml_response.strip():
            return DownloadResponse(
                success=False,
                package_id=package_id,
                message="Respuesta SOAP vacía.",
            )

        if not self._looks_like_xml(xml_response):
            return DownloadResponse(
                success=False,
                package_id=package_id,
                message="Respuesta SOAP inválida.",
            )

        status_code = self._find_value(
            xml_response,
            "CodEstatus",
        )

        message = self._find_value(
            xml_response,
            "Mensaje",
        )

        content_text = self._find_value(
            xml_response,
            "Paquete",
        )

        status_code = unescape(
            status_code or ""
        ).strip()

        message = unescape(
            message or ""
        ).strip()

        content = self._decode_content(
            content_text
        )

        success = (
            status_code == "5000"
            and bool(content)
        )

        return DownloadResponse(
            success=success,
            status_code=status_code,
            message=message,
            package_id=package_id,
            content=content,
        )

    def _find_value(
        self,
        xml_response: str,
        element_name: str,
    ) -> str | None:
        """Busca un elemento XML ignorando namespaces."""

        pattern = (
            rf"<(?:[\w.-]+:)?{re.escape(element_name)}"
            rf"\b[^>]*>(.*?)"
            rf"</(?:[\w.-]+:)?{re.escape(element_name)}>"
        )

        match = re.search(
            pattern,
            xml_response,
            flags=re.IGNORECASE | re.DOTALL,
        )

        if match:
            return match.group(1)

        return None

    def _decode_content(
        self,
        value: str | None,
    ) -> bytes:
        """Decodifica contenido Base64."""

        if not value:
            return b""

        try:
            return base64.b64decode(
                value.strip(),
                validate=True,
            )
        except (ValueError, base64.binascii.Error):
            return b""

    def _looks_like_xml(
        self,
        xml_response: str,
    ) -> bool:
        """Valida de forma básica la respuesta."""

        value = xml_response.strip()

        return (
            value.startswith("<")
            and value.endswith(">")
        )
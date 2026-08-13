"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_response.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape


@dataclass(slots=True)
class RequestResponse:
    """Resultado de una solicitud de descarga SAT."""

    success: bool
    status_code: str = ""
    message: str = ""
    request_id: str = ""


class RequestResponseParser:
    """Procesa la respuesta XML de SolicitaDescarga."""

    def parse(
        self,
        xml_response: str,
    ) -> RequestResponse:
        """Extrae el resultado de la solicitud."""

        if not xml_response.strip():
            return RequestResponse(
                success=False,
                message="Respuesta SOAP vacía.",
            )

        if not self._looks_like_xml(xml_response):
            return RequestResponse(
                success=False,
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

        request_id = self._find_value(
            xml_response,
            "IdSolicitud",
        )

        status_code = unescape(status_code or "").strip()
        message = unescape(message or "").strip()
        request_id = unescape(request_id or "").strip()

        success = (
            status_code == "5000"
            or "aceptada" in message.lower()
        )

        if success:
            return RequestResponse(
                success=True,
                status_code=status_code,
                message=message,
                request_id=request_id,
            )

        return RequestResponse(
            success=False,
            status_code=status_code,
            message=message,
            request_id=request_id,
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
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_response.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape


@dataclass(slots=True)
class VerifyResponse:
    """Resultado procesado de VerificaSolicitudDescarga."""

    success: bool
    status_code: str = ""
    message: str = ""
    request_status: str = ""
    request_status_code: str = ""
    number_of_cfdis: int = 0
    packages: tuple[str, ...] = ()


class VerifyResponseParser:
    """Procesa la respuesta SOAP de VerificaSolicitudDescarga."""

    def parse(
        self,
        xml_response: str,
    ) -> VerifyResponse:
        """Extrae el estado de una solicitud SAT."""

        if not xml_response.strip():
            return VerifyResponse(
                success=False,
                message="Respuesta SOAP vacía.",
            )

        if not self._looks_like_xml(xml_response):
            return VerifyResponse(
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

        request_status = self._find_value(
            xml_response,
            "EstadoSolicitud",
        )

        request_status_code = self._find_value(
            xml_response,
            "CodigoEstadoSolicitud",
        )

        number_text = self._find_value(
            xml_response,
            "NumeroCFDIs",
        )

        packages = self._find_values(
            xml_response,
            "IdsPaquetes",
        )

        status_code = unescape(
            status_code or ""
        ).strip()

        message = unescape(
            message or ""
        ).strip()

        request_status = unescape(
            request_status or ""
        ).strip()

        request_status_code = unescape(
            request_status_code or ""
        ).strip()

        number_of_cfdis = self._parse_integer(
            number_text
        )

        success = (
            status_code == "5000"
            or "exitosa" in message.lower()
            or "aceptada" in message.lower()
        )

        return VerifyResponse(
            success=success,
            status_code=status_code,
            message=message,
            request_status=request_status,
            request_status_code=request_status_code,
            number_of_cfdis=number_of_cfdis,
            packages=tuple(packages),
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

    def _find_values(
        self,
        xml_response: str,
        element_name: str,
    ) -> list[str]:
        """Busca múltiples elementos XML con el mismo nombre."""

        pattern = (
            rf"<(?:[\w.-]+:)?{re.escape(element_name)}"
            rf"\b[^>]*>(.*?)"
            rf"</(?:[\w.-]+:)?{re.escape(element_name)}>"
        )

        values = re.findall(
            pattern,
            xml_response,
            flags=re.IGNORECASE | re.DOTALL,
        )

        return [
            unescape(value).strip()
            for value in values
            if value.strip()
        ]

    def _parse_integer(
        self,
        value: str | None,
    ) -> int:
        """Convierte un valor numérico a entero."""

        if not value:
            return 0

        try:
            return int(value.strip())
        except ValueError:
            return 0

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
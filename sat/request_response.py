"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_response.py
Versión    : 2.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass

from sat import soap_xml


@dataclass(slots=True)
class RequestResponse:
    """Resultado de una solicitud de descarga SAT."""

    success: bool
    status_code: str = ""
    message: str = ""
    request_id: str = ""


class RequestResponseParser:
    """Procesa la respuesta de SolicitaDescarga (Emitidos/Recibidos/Folio)."""

    def parse(self, xml_response: str) -> RequestResponse:
        if not xml_response or not xml_response.strip():
            return RequestResponse(success=False, message="Respuesta SOAP vacía.")

        root = soap_xml.parse(xml_response)

        if root is None:
            return RequestResponse(success=False, message="Respuesta SOAP inválida.")

        status_code = soap_xml.find_value(root, "CodEstatus")
        request_id = soap_xml.find_value(root, "IdSolicitud")

        return RequestResponse(
            success=status_code == "5000" and bool(request_id),
            status_code=status_code,
            message=soap_xml.find_value(root, "Mensaje"),
            request_id=request_id,
        )

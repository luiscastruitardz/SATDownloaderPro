"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_response.py
Versión    : 2.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass

from sat import soap_xml

# EstadoSolicitud del SAT.
REQUEST_STATUS_TEXT = {
    "1": "Aceptada",
    "2": "En proceso",
    "3": "Terminada",
    "4": "Error",
    "5": "Rechazada",
    "6": "Vencida",
}

# CodigoEstadoSolicitud del SAT.
REQUEST_CODE_TEXT = {
    "5000": "Solicitud recibida con éxito",
    "5002": "Se agotaron las solicitudes de por vida con los mismos parámetros",
    "5003": "Se supera el tope máximo de CFDI o Metadata",
    "5004": "No se encontró información para los parámetros",
    "5005": "Ya existe una solicitud vigente con los mismos parámetros",
}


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

    @property
    def is_finished(self) -> bool:
        """Terminada: los paquetes ya se pueden descargar."""
        return self.success and self.request_status == "3"

    @property
    def is_in_progress(self) -> bool:
        """Aceptada o en proceso: hay que volver a consultar más tarde."""
        return self.success and self.request_status in ("1", "2")

    @property
    def is_failed(self) -> bool:
        """Error, rechazada o vencida: no habrá paquetes."""
        return self.success and self.request_status in ("4", "5", "6")

    @property
    def status_text(self) -> str:
        text = REQUEST_STATUS_TEXT.get(self.request_status, "Desconocido")
        detail = REQUEST_CODE_TEXT.get(self.request_status_code, "")
        return f"{text}: {detail}" if detail and self.request_status_code != "5000" else text


class VerifyResponseParser:
    """Procesa la respuesta SOAP de VerificaSolicitudDescarga."""

    def parse(self, xml_response: str) -> VerifyResponse:
        if not xml_response or not xml_response.strip():
            return VerifyResponse(success=False, message="Respuesta SOAP vacía.")

        root = soap_xml.parse(xml_response)

        if root is None:
            return VerifyResponse(success=False, message="Respuesta SOAP inválida.")

        status_code = soap_xml.find_value(root, "CodEstatus")

        return VerifyResponse(
            success=status_code == "5000",
            status_code=status_code,
            message=soap_xml.find_value(root, "Mensaje"),
            request_status=soap_xml.find_value(root, "EstadoSolicitud"),
            request_status_code=soap_xml.find_value(root, "CodigoEstadoSolicitud"),
            number_of_cfdis=self._integer(soap_xml.find_value(root, "NumeroCFDIs")),
            packages=tuple(soap_xml.find_values(root, "IdsPaquetes")),
        )

    @staticmethod
    def _integer(value: str) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

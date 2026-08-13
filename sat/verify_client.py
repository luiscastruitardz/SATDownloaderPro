"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_client.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from html import escape

from sat.soap_client import SoapClient


class VerifyClient:
    """Cliente SOAP para consultar solicitudes SAT."""

    SOAP_ACTION = (
        "http://DescargaMasivaTerceros.sat.gob.mx/"
        "IVerificaSolicitudDescargaService/"
        "VerificaSolicitudDescarga"
    )

    ENDPOINT = (
        "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/"
        "VerificaSolicitudDescargaService.svc"
    )

    def __init__(self) -> None:
        self._soap = SoapClient()

    def build_request(
        self,
        request_id: str,
    ) -> str:
        """Construye la solicitud SOAP de consulta."""

        if not request_id.strip():
            raise ValueError(
                "request_id es obligatorio."
            )

        return f"""<s:Envelope
    xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"
    xmlns:des="http://DescargaMasivaTerceros.sat.gob.mx">
    <s:Header/>
    <s:Body>
        <des:VerificaSolicitudDescarga>
            <des:solicitud>
                <des:IdSolicitud>{escape(request_id)}</des:IdSolicitud>
            </des:solicitud>
        </des:VerificaSolicitudDescarga>
    </s:Body>
</s:Envelope>"""

    def build_headers(
        self,
        token: str,
    ) -> dict[str, str]:
        """Construye los encabezados requeridos por el SAT."""

        if not token.strip():
            raise ValueError(
                "token es obligatorio."
            )

        return {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": self.SOAP_ACTION,
            "Authorization": (
                f'WRAP access_token="{token}"'
            ),
        }

    def send(
        self,
        request_id: str,
        token: str,
    ) -> str:
        """Envía la consulta de estado al SAT."""

        envelope = self.build_request(
            request_id
        )

        return self._soap.post(
            url=self.endpoint(),
            envelope=envelope,
            headers=self.build_headers(token),
        )

    def endpoint(self) -> str:
        """Devuelve el endpoint de VerificaSolicitudDescarga."""

        return self.ENDPOINT

    def soap_client(self) -> SoapClient:
        """Devuelve el cliente SOAP."""

        return self._soap
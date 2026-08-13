"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_client.py
Versión    : 1.2.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from html import escape

from sat.request_manager import DownloadParameters
from sat.soap_client import SoapClient


class RequestClient:
    """Cliente SOAP para solicitar descargas al SAT."""

    SOAP_ACTION = (
        "http://DescargaMasivaTerceros.sat.gob.mx/"
        "ISolicitaDescargaService/SolicitaDescarga"
    )

    ENDPOINT = (
        "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/"
        "SolicitaDescargaService.svc"
    )

    def __init__(self) -> None:
        self._soap = SoapClient()

    def build_request(
        self,
        parameters: DownloadParameters,
    ) -> str:
        """Construye el SOAP de SolicitaDescarga."""

        return f"""<s:Envelope
    xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"
    xmlns:des="http://DescargaMasivaTerceros.sat.gob.mx">
    <s:Header/>
    <s:Body>
        <des:SolicitaDescarga>
            <des:solicitud>
                <des:RfcSolicitante>
                    {escape(parameters.rfc_emisor)}
                </des:RfcSolicitante>
                <des:FechaInicial>
                    {escape(parameters.start_date)}
                </des:FechaInicial>
                <des:FechaFinal>
                    {escape(parameters.end_date)}
                </des:FechaFinal>
                <des:TipoSolicitud>
                    {escape(parameters.document_type.value)}
                </des:TipoSolicitud>
                <des:RfcEmisor>
                    {escape(parameters.rfc_emisor)}
                </des:RfcEmisor>
                <des:RfcReceptor>
                    {escape(parameters.rfc_receptor)}
                </des:RfcReceptor>
            </des:solicitud>
        </des:SolicitaDescarga>
    </s:Body>
</s:Envelope>"""

    def build_headers(
        self,
        token: str,
    ) -> dict[str, str]:
        """Construye los encabezados requeridos por el SAT."""

        return {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": self.SOAP_ACTION,
            "Authorization": (
                f'WRAP access_token="{token}"'
            ),
        }

    def send(
        self,
        envelope: str,
        token: str,
    ) -> str:
        """Envía la solicitud SOAP al SAT."""

        return self._soap.post(
            url=self.endpoint(),
            envelope=envelope,
            headers=self.build_headers(token),
        )

    def endpoint(self) -> str:
        """Devuelve el endpoint de SolicitaDescarga."""

        return self.ENDPOINT

    def soap_client(self) -> SoapClient:
        """Devuelve el cliente SOAP."""

        return self._soap
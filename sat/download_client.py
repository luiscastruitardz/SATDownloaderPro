"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_client.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from html import escape

from sat.soap_client import SoapClient


class DownloadClient:
    """Cliente SOAP para descargar paquetes del SAT."""

    SOAP_ACTION = (
        "http://DescargaMasivaTerceros.sat.gob.mx/"
        "IDescargaMasivaTercerosService/"
        "DescargaMasivaTerceros"
    )

    ENDPOINT = (
        "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/"
        "DescargaMasivaTercerosService.svc"
    )

    def __init__(self) -> None:
        self._soap = SoapClient()

    def build_request(
        self,
        package_id: str,
    ) -> str:
        """Construye la solicitud SOAP de descarga."""

        if not package_id.strip():
            raise ValueError(
                "package_id es obligatorio."
            )

        return f"""<s:Envelope
    xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"
    xmlns:des="http://DescargaMasivaTerceros.sat.gob.mx">
    <s:Header/>
    <s:Body>
        <des:DescargaMasivaTerceros>
            <des:peticionDescarga>
                <des:Paquete>{escape(package_id)}</des:Paquete>
            </des:peticionDescarga>
        </des:DescargaMasivaTerceros>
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
        package_id: str,
        token: str,
    ) -> str:
        """Envía la solicitud de descarga al SAT."""

        envelope = self.build_request(
            package_id
        )

        return self._soap.post(
            url=self.endpoint(),
            envelope=envelope,
            headers=self.build_headers(token),
        )

    def endpoint(self) -> str:
        """Devuelve el endpoint de descarga."""

        return self.ENDPOINT

    def soap_client(self) -> SoapClient:
        """Devuelve el cliente SOAP."""

        return self._soap
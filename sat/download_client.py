"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_client.py
Versión    : 2.0.0
Autor      : Luis Castruita

Descripción:
    Cliente de descarga de paquetes (Descargar).
===============================================================================
"""

from __future__ import annotations

from sat import endpoints
from sat.signed_client import SignedClient


class DownloadClient(SignedClient):
    """Arma, firma y envía la descarga de un paquete."""

    SOAP_ACTION = endpoints.DOWNLOAD_ACTION

    def build_request(self, package_id: str) -> str:
        if not package_id or not package_id.strip():
            raise ValueError("package_id es obligatorio.")

        return self.signer.signed_request(
            operation="PeticionDescargaMasivaTercerosEntrada",
            node="peticionDescarga",
            attributes={
                "IdPaquete": package_id.strip(),
                "RfcSolicitante": self.rfc,
            },
        )

    def build_headers(self, token: str) -> dict[str, str]:
        return endpoints.token_headers(self.SOAP_ACTION, token)

    def send(self, package_id: str, token: str) -> str:
        headers = self.build_headers(token)

        return self._soap.post(
            url=self.endpoint(),
            envelope=self.build_request(package_id),
            headers=headers,
            timeout=120,
        )

    def endpoint(self) -> str:
        return endpoints.DOWNLOAD_URL

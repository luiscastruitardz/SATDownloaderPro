"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/verify_client.py
Versión    : 2.0.0
Autor      : Luis Castruita

Descripción:
    Cliente de VerificaSolicitudDescarga.
===============================================================================
"""

from __future__ import annotations

from sat import endpoints
from sat.signed_client import SignedClient


class VerifyClient(SignedClient):
    """Arma, firma y envía la consulta de una solicitud."""

    SOAP_ACTION = endpoints.VERIFY_ACTION

    def build_request(self, request_id: str) -> str:
        if not request_id or not request_id.strip():
            raise ValueError("request_id es obligatorio.")

        return self.signer.signed_request(
            operation="VerificaSolicitudDescarga",
            node="solicitud",
            attributes={
                "IdSolicitud": request_id.strip(),
                "RfcSolicitante": self.rfc,
            },
        )

    def build_headers(self, token: str) -> dict[str, str]:
        return endpoints.token_headers(self.SOAP_ACTION, token)

    def send(self, request_id: str, token: str) -> str:
        headers = self.build_headers(token)

        return self._soap.post(
            url=self.endpoint(),
            envelope=self.build_request(request_id),
            headers=headers,
        )

    def endpoint(self) -> str:
        return endpoints.VERIFY_URL

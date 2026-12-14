"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_client.py
Versión    : 2.0.0
Autor      : Luis Castruita

Descripción:
    Cliente de SolicitaDescarga (emitidos, recibidos y folio).
===============================================================================
"""

from __future__ import annotations

from sat import endpoints
from sat.request_manager import (
    DownloadParameters,
    FolioParameters,
    RequestManager,
)
from sat.signed_client import SignedClient


class RequestClient(SignedClient):
    """Arma, firma y envía solicitudes de descarga."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._manager = RequestManager()
        self._last_operation = "SolicitaDescargaEmitidos"

    def build_request(
        self,
        parameters: DownloadParameters | FolioParameters,
    ) -> str:
        """Sobre SOAP firmado para la solicitud."""

        if isinstance(parameters, FolioParameters):
            operation = "SolicitaDescargaFolio"
            attributes = {
                "RfcSolicitante": parameters.rfc,
                "Folio": parameters.uuid,
            }
            lists = {}
        else:
            operation = self._manager.operation(parameters)
            attributes = self._manager.attributes(parameters)
            lists = self._manager.lists(parameters)

        self._last_operation = operation

        return self.signer.signed_request(
            operation=operation,
            node="solicitud",
            attributes=attributes,
            lists=lists,
        )

    def soap_action(self, operation: str | None = None) -> str:
        return endpoints.REQUEST_ACTION.format(
            operation=operation or self._last_operation
        )

    def build_headers(
        self,
        token: str,
        operation: str | None = None,
    ) -> dict[str, str]:
        return endpoints.token_headers(self.soap_action(operation), token)

    def send(
        self,
        envelope: str,
        token: str,
        operation: str | None = None,
    ) -> str:
        return self._soap.post(
            url=self.endpoint(),
            envelope=envelope,
            headers=self.build_headers(token, operation),
        )

    def endpoint(self) -> str:
        return endpoints.REQUEST_URL

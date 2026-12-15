"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/signed_client.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Base de los clientes que firman sus peticiones con la e.firma.
===============================================================================
"""

from __future__ import annotations

from sat.fiel import Fiel
from sat.soap_client import SoapClient
from sat.soap_signer import SoapSigner


class SignedClient:
    """Cliente SOAP que necesita la e.firma para firmar cada petición."""

    def __init__(
        self,
        fiel: Fiel | None = None,
        soap: SoapClient | None = None,
    ) -> None:
        self._soap = soap or SoapClient()
        self._signer: SoapSigner | None = None

        if fiel is not None:
            self.configure(fiel)

    def configure(self, fiel: Fiel) -> None:
        """Asigna la e.firma con la que se firmarán las peticiones."""

        self._signer = SoapSigner(fiel)

    @property
    def signer(self) -> SoapSigner:
        if self._signer is None:
            raise RuntimeError(
                "No se ha cargado la e.firma para firmar peticiones."
            )

        return self._signer

    @property
    def rfc(self) -> str:
        return self.signer.fiel.rfc

    def soap_client(self) -> SoapClient:
        return self._soap

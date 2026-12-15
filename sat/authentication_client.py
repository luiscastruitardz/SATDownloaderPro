"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_client.py
Versión    : 2.0.0
Autor      : Luis Castruita

Descripción:
    Cliente del servicio de autenticación (Autentica) del SAT.
===============================================================================
"""

from __future__ import annotations

from datetime import datetime

from sat import endpoints
from sat.signed_client import SignedClient


class AuthenticationClient(SignedClient):
    """Arma, firma y envía la petición Autentica."""

    ACTION = endpoints.AUTH_ACTION

    def endpoint(self) -> str:
        return endpoints.AUTH_URL

    def build_envelope(
        self,
        created: datetime | None = None,
        token_id: str | None = None,
    ) -> str:
        """Sobre WS-Security firmado con la e.firma."""

        return self.signer.authentication(
            created=created,
            token_id=token_id,
        )

    def send(self, envelope: str) -> str:
        return self._soap.post(
            url=self.endpoint(),
            envelope=envelope,
            headers={
                "Content-Type": "text/xml; charset=utf-8",
                "SOAPAction": self.ACTION,
            },
        )

    def client(self):
        return self._soap

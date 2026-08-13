"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/authentication_transport.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.authentication_client import AuthenticationClient
from sat.soap_client import SoapClient


class AuthenticationTransport:
    """Transporta la petición de autenticación hacia el SAT."""

    def __init__(self) -> None:
        self._soap = SoapClient()
        self._client = AuthenticationClient()

    def endpoint(self) -> str:
        return self._client.endpoint()

    def send(self, envelope: str) -> str:
        return self._soap.post(
            url=self.endpoint(),
            envelope=envelope,
            headers={
                "Content-Type": "text/xml; charset=utf-8",
                "SOAPAction": self._client.ACTION,
            },
        )
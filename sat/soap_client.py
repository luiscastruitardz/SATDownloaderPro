"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/soap_client.py
Versión    : 2.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import requests

from sat.soap_xml import fault_message


class SatServiceError(RuntimeError):
    """El SAT respondió con error (HTTP o SOAP Fault)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class SoapClient:
    """Cliente base para comunicaciones SOAP con el SAT."""

    def post(
        self,
        url: str,
        envelope: str,
        headers: dict[str, str] | None = None,
        timeout: int = 30,
    ) -> str:
        """Envía una petición SOAP y devuelve la respuesta."""

        try:
            response = requests.post(
                url,
                data=envelope.encode("utf-8"),
                headers=headers or {
                    "Content-Type": "text/xml; charset=utf-8",
                },
                timeout=timeout,
            )
        except requests.RequestException as error:
            raise SatServiceError(
                f"No se pudo conectar con el SAT: {error}"
            ) from error

        if response.status_code >= 400:
            detail = fault_message(response.text) or response.reason
            raise SatServiceError(
                f"El SAT respondió con error {response.status_code}: {detail}",
                response.status_code,
            )

        return response.text

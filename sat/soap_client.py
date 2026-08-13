"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/soap_client.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import requests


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

        response = requests.post(
            url,
            data=envelope.encode("utf-8"),
            headers=headers or {
                "Content-Type": "text/xml; charset=utf-8",
            },
            timeout=timeout,
        )

        response.raise_for_status()

        return response.text
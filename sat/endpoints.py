"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/endpoints.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Direcciones y SOAPAction del web service de descarga masiva (CFDI, v1.5).
===============================================================================
"""

from __future__ import annotations


AUTH_URL = (
    "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/"
    "Autenticacion/Autenticacion.svc"
)
REQUEST_URL = (
    "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/"
    "SolicitaDescargaService.svc"
)
VERIFY_URL = (
    "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/"
    "VerificaSolicitudDescargaService.svc"
)
DOWNLOAD_URL = (
    "https://cfdidescargamasiva.clouda.sat.gob.mx/"
    "DescargaMasivaService.svc"
)

AUTH_ACTION = "http://DescargaMasivaTerceros.gob.mx/IAutenticacion/Autentica"
REQUEST_ACTION = (
    "http://DescargaMasivaTerceros.sat.gob.mx/"
    "ISolicitaDescargaService/{operation}"
)
VERIFY_ACTION = (
    "http://DescargaMasivaTerceros.sat.gob.mx/"
    "IVerificaSolicitudDescargaService/VerificaSolicitudDescarga"
)
DOWNLOAD_ACTION = (
    "http://DescargaMasivaTerceros.sat.gob.mx/"
    "IDescargaMasivaTercerosService/Descargar"
)


def token_headers(action: str, token: str) -> dict[str, str]:
    """Encabezados de una petición autenticada con el token del SAT."""

    if not token or not token.strip():
        raise ValueError("token es obligatorio.")

    return {
        "Content-Type": "text/xml; charset=utf-8",
        "SOAPAction": action,
        "Authorization": f'WRAP access_token="{token}"',
    }

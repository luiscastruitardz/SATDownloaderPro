"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_manager.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass

from models.enums import DocumentType


@dataclass(slots=True)
class DownloadParameters:
    """Parámetros de una solicitud SAT."""

    document_type: DocumentType
    start_date: str
    end_date: str
    rfc_emisor: str = ""
    rfc_receptor: str = ""


class RequestManager:
    """Administrador de solicitudes SAT."""

    def create_request(
        self,
        parameters: DownloadParameters,
    ) -> str:

        del parameters

        return "REQUEST-DEMO-0001"
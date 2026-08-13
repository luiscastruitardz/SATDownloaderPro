"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_builder.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.request_manager import DownloadParameters


class RequestBuilder:
    """Construye los parámetros de una solicitud SAT."""

    def build(
        self,
        document_type,
        start_date: str,
        end_date: str,
        rfc_emisor: str = "",
        rfc_receptor: str = "",
    ) -> DownloadParameters:
        return DownloadParameters(
            document_type=document_type,
            start_date=start_date,
            end_date=end_date,
            rfc_emisor=rfc_emisor,
            rfc_receptor=rfc_receptor,
        )
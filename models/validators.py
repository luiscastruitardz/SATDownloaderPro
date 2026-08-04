"""
===============================================================================
SAT Downloader Pro
Archivo    : models/validators.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from models.entities import DownloadRequest


class DownloadRequestValidator:
    """Validador de solicitudes de descarga."""

    @staticmethod
    def validate(request: DownloadRequest) -> None:

        if not request.request_id.strip():
            raise ValueError("El request_id es obligatorio.")
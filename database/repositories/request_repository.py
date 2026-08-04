"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_repository.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from database.repositories.download_request_repository import (
    DownloadRequestRepository,
)


class RequestRepository(DownloadRequestRepository):
    """
    Repositorio principal para las solicitudes SAT.

    Por ahora hereda toda la funcionalidad de
    DownloadRequestRepository.
    """
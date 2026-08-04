"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/download_request_repository.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from database.database import DatabaseManager
from models.entities import DownloadRequest


class DownloadRequestRepository:
    """Repositorio para DownloadRequest."""

    def __init__(self, database: DatabaseManager) -> None:
        self._database = database
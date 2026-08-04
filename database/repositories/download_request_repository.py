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

    def save(self, request: DownloadRequest) -> None:
        """Guarda una solicitud de descarga."""

        sql = """
        INSERT INTO download_requests
        (
            request_id,
            request_type,
            status,
            created_at
        )
        VALUES
        (
            ?, ?, ?, ?
        )
        """

        cursor = self._database.connection.cursor()

        cursor.execute(
            sql,
            (
                request.request_id,
                request.request_type.value,
                request.status.value,
                request.created_at.isoformat(),
            ),
        )

        self._database.connection.commit()

        cursor.close()
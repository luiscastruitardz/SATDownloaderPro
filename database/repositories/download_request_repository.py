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
        """
        Guarda una solicitud de descarga.
        """

        sql = """
        INSERT INTO system_info
        (
            id,
            database_version,
            created_at
        )
        VALUES
        (
            1,
            1,
            ?
        )
        """

        cursor = self._database.connection.cursor()

        cursor.execute(
            sql,
            (
                request.created_at.isoformat(),
            ),
        )

        self._database.connection.commit()

        cursor.close()
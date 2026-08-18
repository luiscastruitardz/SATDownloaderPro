"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/download_request_repository.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from datetime import datetime

from database.database import DatabaseManager
from models.entities import DownloadRequest
from models.enums import DownloadStatus, RequestType


class DownloadRequestRepository:
    """Repositorio para DownloadRequest."""

    def __init__(self, database: DatabaseManager) -> None:
        self._database = database

    def save(self, request: DownloadRequest) -> None:

        sql = """
        INSERT INTO download_requests
        (
            request_id,
            request_type,
            status,
            created_at
        )
        VALUES (?, ?, ?, ?)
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

    def get_by_id(
        self,
        request_id: str,
    ) -> DownloadRequest | None:

        sql = """
        SELECT
            request_id,
            request_type,
            status,
            created_at
        FROM download_requests
        WHERE request_id = ?
        """

        cursor = self._database.connection.cursor()

        cursor.execute(sql, (request_id,))

        row = cursor.fetchone()

        cursor.close()

        if row is None:
            return None

        return DownloadRequest(
            request_id=row["request_id"],
            request_type=RequestType(row["request_type"]),
            status=DownloadStatus(row["status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def update_status(
        self,
        request_id: str,
        status: DownloadStatus,
    ) -> None:

        sql = """
        UPDATE download_requests
        SET status = ?
        WHERE request_id = ?
        """

        cursor = self._database.connection.cursor()

        cursor.execute(
            sql,
            (
                status.value,
                request_id,
            ),
        )

        self._database.connection.commit()

        cursor.close()

    def list_all(self) -> list[DownloadRequest]:

        sql = """
        SELECT
            request_id,
            request_type,
            status,
            created_at
        FROM download_requests
        ORDER BY created_at DESC
        """

        cursor = self._database.connection.cursor()

        cursor.execute(sql)

        rows = cursor.fetchall()

        cursor.close()

        return [
            DownloadRequest(
                request_id=row["request_id"],
                request_type=RequestType(row["request_type"]),
                status=DownloadStatus(row["status"]),
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]
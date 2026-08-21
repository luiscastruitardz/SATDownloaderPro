"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/download_package_repository.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from datetime import datetime

from database.database import DatabaseManager
from models.entities import DownloadPackage
from models.enums import DownloadStatus


class DownloadPackageRepository:
    """Repositorio para paquetes SAT."""

    def __init__(
        self,
        database: DatabaseManager,
    ) -> None:
        self._database = database

    def save(
        self,
        package: DownloadPackage,
    ) -> None:
        sql = """
        INSERT INTO download_packages
        (
            package_id,
            request_id,
            status,
            created_at
        )
        VALUES (?, ?, ?, ?)
        """

        cursor = self._database.connection.cursor()

        cursor.execute(
            sql,
            (
                package.package_id,
                package.request_id,
                package.status.value,
                package.created_at.isoformat(),
            ),
        )

        cursor.close()

    def get_by_id(
        self,
        package_id: str,
    ) -> DownloadPackage | None:
        sql = """
        SELECT
            package_id,
            request_id,
            status,
            created_at,
            downloaded_at
        FROM download_packages
        WHERE package_id = ?
        """

        cursor = self._database.connection.cursor()

        cursor.execute(
            sql,
            (package_id,),
        )

        row = cursor.fetchone()

        cursor.close()

        if row is None:
            return None

        return DownloadPackage(
            package_id=row["package_id"],
            request_id=row["request_id"],
            status=DownloadStatus(row["status"]),
            created_at=datetime.fromisoformat(
                row["created_at"]
            ),
            downloaded_at=(
                datetime.fromisoformat(
                    row["downloaded_at"]
                )
                if row["downloaded_at"] is not None
                else None
            ),
        )

    def list_by_request(
        self,
        request_id: str,
    ) -> list[DownloadPackage]:
        sql = """
        SELECT
            package_id,
            request_id,
            status,
            created_at,
            downloaded_at
        FROM download_packages
        WHERE request_id = ?
        ORDER BY created_at
        """

        cursor = self._database.connection.cursor()

        cursor.execute(
            sql,
            (request_id,),
        )

        rows = cursor.fetchall()

        cursor.close()

        return [
            DownloadPackage(
                package_id=row["package_id"],
                request_id=row["request_id"],
                status=DownloadStatus(row["status"]),
                created_at=datetime.fromisoformat(
                    row["created_at"]
                ),
                downloaded_at=(
                    datetime.fromisoformat(
                        row["downloaded_at"]
                    )
                    if row["downloaded_at"] is not None
                    else None
                ),
            )
            for row in rows
        ]

    def update_status(
        self,
        package_id: str,
        status: DownloadStatus,
    ) -> None:
        if status == DownloadStatus.COMPLETED:
            sql = """
            UPDATE download_packages
            SET
                status = ?,
                downloaded_at = COALESCE(
                    downloaded_at,
                    ?
                )
            WHERE package_id = ?
            """

            parameters = (
                status.value,
                datetime.now().isoformat(),
                package_id,
            )

        else:
            sql = """
            UPDATE download_packages
            SET status = ?
            WHERE package_id = ?
            """

            parameters = (
                status.value,
                package_id,
            )

        cursor = self._database.connection.cursor()

        cursor.execute(
            sql,
            parameters,
        )

        cursor.close()
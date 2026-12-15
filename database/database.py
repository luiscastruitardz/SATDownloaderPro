"""
===============================================================================
SAT Downloader Pro
Archivo    : database/database.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import sqlite3

from database.exceptions import (
    DatabaseConnectionError,
    DatabaseExecutionError,
)
from database.schema import DatabaseSchema
from shared.constants import Constants
from shared.paths import Paths


class DatabaseManager:
    """Administrador de SQLite."""

    def __init__(self) -> None:
        self._connection: sqlite3.Connection | None = None

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise DatabaseConnectionError(
                "La base de datos no está abierta."
            )
        return self._connection

    def connect(self) -> None:
        """Abre la conexión con SQLite."""

        try:
            Paths.create_directories()

            self._connection = sqlite3.connect(
                Paths.DATABASE_FILE,
                timeout=Constants.SQLITE_TIMEOUT,
            )

            self.connection.row_factory = sqlite3.Row

            if Constants.SQLITE_FOREIGN_KEYS:
                self.connection.execute(
                    "PRAGMA foreign_keys = ON"
                )
        except sqlite3.Error as exc:
            raise DatabaseConnectionError(str(exc)) from exc

    def disconnect(self) -> None:
        """Cierra la conexión."""

        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def initialize(self) -> None:
        """Crea el esquema inicial."""

        try:
            cursor = self.connection.cursor()

            self.connection.execute(
                "BEGIN"
            )

            for sql in DatabaseSchema.TABLES:
                cursor.execute(sql)

            row = cursor.execute(
                """
                SELECT database_version
                FROM system_info
                WHERE id = 1
                """
            ).fetchone()

            current_version = (
                row["database_version"]
                if row is not None
                else 0
            )

            for version in sorted(
                DatabaseSchema.MIGRATIONS
            ):
                if version <= current_version:
                    continue

                if version > Constants.DATABASE_VERSION:
                    break

                for migration_sql in (
                    DatabaseSchema.MIGRATIONS[version]
                ):
                    cursor.execute(migration_sql)

                current_version = version

            cursor.execute(
                """
                INSERT OR REPLACE INTO system_info
                (
                    id,
                    database_version,
                    created_at
                )
                VALUES (?, ?, ?)
                """,
                (
                    1,
                    Constants.DATABASE_VERSION,
                    __import__(
                        "datetime"
                    ).datetime.now().isoformat(),
                ),
            )

            self.connection.commit()
            cursor.close()

        except sqlite3.Error as exc:
            self.connection.rollback()
            raise DatabaseExecutionError(
                str(exc)
            ) from exc

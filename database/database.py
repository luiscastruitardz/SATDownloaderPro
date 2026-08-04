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
            raise RuntimeError("La base de datos no está abierta.")
        return self._connection

    def connect(self) -> None:
        Paths.create_directories()

        self._connection = sqlite3.connect(
            Paths.DATABASE_FILE,
            timeout=Constants.SQLITE_TIMEOUT,
        )

        self.connection.row_factory = sqlite3.Row

    def disconnect(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def initialize(self) -> None:
        cursor = self.connection.cursor()

        for sql in DatabaseSchema.TABLES:
            cursor.execute(sql)

        self.connection.commit()
        cursor.close()
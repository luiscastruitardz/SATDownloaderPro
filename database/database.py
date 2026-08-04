"""
===============================================================================
SAT Downloader Pro
Archivo    : database/database.py
Versión    : 0.1.0
Autor      : Luis Castruita

Descripción:
    Motor principal de acceso a SQLite.

Responsabilidades:
    - Abrir y cerrar la conexión.
    - Inicializar SQLite.
    - Configurar PRAGMA.
    - Proveer una conexión única al resto del sistema.
===============================================================================
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from database.exceptions import (
    DatabaseConnectionError,
)
from shared.constants import Constants
from shared.paths import Paths


class DatabaseManager:
    """
    Administra la conexión con SQLite.
    """

    def __init__(self) -> None:

        self._connection: Optional[sqlite3.Connection] = None

        self._database_file: Path = Paths.DATABASE_FILE

    # =========================================================================
    # Conexión
    # =========================================================================

    @property
    def connection(self) -> sqlite3.Connection:
        """
        Devuelve la conexión activa.

        Raises
        ------
        DatabaseConnectionError
            Si la conexión aún no ha sido abierta.
        """

        if self._connection is None:
            raise DatabaseConnectionError(
                "La conexión con la base de datos no está abierta."
            )

        return self._connection

    def connect(self) -> None:
        """
        Abre la conexión con SQLite.
        """

        if self._connection is not None:
            return

        try:

            Paths.create_directories()

            self._connection = sqlite3.connect(
                self._database_file,
                timeout=Constants.SQLITE_TIMEOUT,
            )

            self._connection.row_factory = sqlite3.Row

            self._initialize_database()

        except sqlite3.Error as exc:

            raise DatabaseConnectionError(
                f"No fue posible abrir la base de datos: {exc}"
            ) from exc

    def disconnect(self) -> None:
        """
        Cierra la conexión.
        """

        if self._connection is None:
            return

        self._connection.close()

        self._connection = None

    # =========================================================================
    # Inicialización SQLite
    # =========================================================================

    def _initialize_database(self) -> None:
        """
        Configuración inicial de SQLite.
        """

        cursor = self.connection.cursor()

        cursor.execute("PRAGMA foreign_keys = ON;")

        cursor.execute("PRAGMA journal_mode = WAL;")

        cursor.execute("PRAGMA synchronous = NORMAL;")

        cursor.close()
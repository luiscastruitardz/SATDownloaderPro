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
    DatabaseExecutionError,
)
from database.schema import DatabaseSchema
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

    # =========================================================================
    # Ejecución de consultas
    # =========================================================================

    def execute(
        self,
        sql: str,
        parameters: tuple = ()
    ) -> sqlite3.Cursor:
        """
        Ejecuta una sentencia SQL.

        Args:
            sql:
                Sentencia SQL.

            parameters:
                Parámetros de la consulta.

        Returns:
            Cursor SQLite.
        """

        try:

            cursor = self.connection.cursor()

            cursor.execute(sql, parameters)

            return cursor

        except sqlite3.Error as exc:

            raise DatabaseExecutionError(
                f"Error ejecutando SQL: {exc}"
            ) from exc

    def execute_many(
        self,
        sql: str,
        parameters: list[tuple]
    ) -> None:
        """
        Ejecuta múltiples sentencias SQL.
        """

        try:

            cursor = self.connection.cursor()

            cursor.executemany(sql, parameters)

            cursor.close()

        except sqlite3.Error as exc:

            raise DatabaseExecutionError(
                f"Error ejecutando múltiples consultas: {exc}"
            ) from exc

    def fetch_one(
        self,
        sql: str,
        parameters: tuple = ()
    ) -> sqlite3.Row | None:
        """
        Devuelve un único registro.
        """

        cursor = self.execute(sql, parameters)

        row = cursor.fetchone()

        cursor.close()

        return row

    def fetch_all(
        self,
        sql: str,
        parameters: tuple = ()
    ) -> list[sqlite3.Row]:
        """
        Devuelve todos los registros.
        """

        cursor = self.execute(sql, parameters)

        rows = cursor.fetchall()

        cursor.close()

        return rows        

    # =========================================================================
    # Transacciones
    # =========================================================================

    def begin_transaction(self) -> None:
        """
        Inicia una transacción.
        """

        self.connection.execute("BEGIN")

    def commit(self) -> None:
        """
        Confirma la transacción.
        """

        self.connection.commit()

    def rollback(self) -> None:
        """
        Cancela la transacción.
        """

        self.connection.rollback()  

    # =========================================================================
    # Inicialización
    # =========================================================================

    def initialize(self) -> None:
        """
        Inicializa completamente la base de datos.

        Si es la primera ejecución crea todas las tablas,
        índices y registros iniciales.
        """

        self.create_tables()

        self.commit()

    def create_tables(self) -> None:
        """
        Crea el esquema completo de la base de datos.
        """

        DatabaseSchema.create_tables(
            self.connection
        )

        DatabaseSchema.create_indexes(
            self.connection
        )

        DatabaseSchema.insert_initial_data(
            self.connection
        )

    def database_exists(self) -> bool:
        """
        Indica si el archivo físico de la base de datos existe.
        """

        return self._database_file.exists()

    def integrity_check(self) -> bool:
        """
        Ejecuta PRAGMA integrity_check.

        Returns
        -------
        bool
            True cuando SQLite reporta que la base es correcta.
        """

        row = self.fetch_one(
            "PRAGMA integrity_check;"
        )

        if row is None:
            return False

        return row[0] == "ok"        

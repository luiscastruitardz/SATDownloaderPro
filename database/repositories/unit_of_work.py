"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/unit_of_work.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from database.database import DatabaseManager


class UnitOfWork:
    """Administrador de transacciones."""

    def __init__(self, database: DatabaseManager) -> None:
        self._database = database

    def __enter__(self) -> DatabaseManager:
        self._database.connect()
        return self._database

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:

        if exc_type is None:
            self._database.connection.commit()
        else:
            self._database.connection.rollback()

        self._database.disconnect()
"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/repository_factory.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from database.database import DatabaseManager
from database.repositories.request_repository import RequestRepository


class RepositoryFactory:
    """Fábrica de repositorios."""

    def __init__(self, database: DatabaseManager) -> None:
        self._database = database

    def request_repository(self) -> RequestRepository:
        """Devuelve el repositorio de solicitudes."""
        return RequestRepository(self._database)
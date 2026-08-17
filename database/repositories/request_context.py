"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_context.py
Versión    : 1.2.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from database.database import DatabaseManager
from database.repositories.download_package_repository import (
    DownloadPackageRepository,
)
from database.repositories.package_service import PackageService
from database.repositories.repository_factory import RepositoryFactory
from database.repositories.request_service import RequestService


class RequestContext:
    """Contexto principal para solicitudes y paquetes SAT."""

    def __init__(self) -> None:
        self.database = DatabaseManager()

        self.repositories = RepositoryFactory(
            self.database,
        )

        self.package_service = PackageService(
            DownloadPackageRepository(
                self.database,
            )
        )

        self.service = RequestService(
            self.repositories.request_repository(),
            self.package_service,
        )
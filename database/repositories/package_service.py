"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/package_service.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from database.repositories.download_package_repository import (
    DownloadPackageRepository,
)
from models.entities import DownloadPackage
from models.enums import DownloadStatus


class PackageService:
    """Servicio para administrar paquetes SAT."""

    def __init__(
        self,
        repository: DownloadPackageRepository,
    ) -> None:
        self._repository = repository

    def create(
        self,
        package: DownloadPackage,
    ) -> None:
        """Valida y guarda un paquete SAT."""

        if not package.package_id.strip():
            raise ValueError(
                "El package_id es obligatorio."
            )

        if not package.request_id.strip():
            raise ValueError(
                "El request_id es obligatorio."
            )

        self._repository.save(package)

    def get(
        self,
        package_id: str,
    ) -> DownloadPackage | None:
        """Obtiene un paquete por su identificador."""

        return self._repository.get_by_id(
            package_id
        )

    def list_by_request(
        self,
        request_id: str,
    ) -> list[DownloadPackage]:
        """Lista los paquetes de una solicitud."""

        return self._repository.list_by_request(
            request_id
        )

    def update_status(
        self,
        package_id: str,
        status: DownloadStatus,
    ) -> None:
        """Actualiza el estado de un paquete."""

        self._repository.update_status(
            package_id,
            status,
        )
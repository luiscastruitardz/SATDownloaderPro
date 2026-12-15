"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/package_facade.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from models.entities import DownloadPackage

from .request_session import RequestSession


class PackageFacade:
    """Fachada para administrar paquetes SAT."""

    def create(
        self,
        package: DownloadPackage,
    ) -> None:
        with RequestSession() as manager:
            manager.create_package(package)

    def get(
        self,
        package_id: str,
    ) -> DownloadPackage | None:
        with RequestSession() as manager:
            return manager.get_package(
                package_id
            )

    def list_by_request(
        self,
        request_id: str,
    ) -> list[DownloadPackage]:
        with RequestSession() as manager:
            return manager.list_packages(
                request_id
            )

    def update_status(
        self,
        package_id: str,
        status,
    ) -> None:
        with RequestSession() as manager:
            manager.update_package_status(
                package_id,
                status,
            )
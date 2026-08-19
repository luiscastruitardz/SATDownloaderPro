"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_manager.py
Versión    : 1.4.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from models.entities import (
    DownloadRequestDetail,
)

from .request_context import RequestContext


class RequestManager:
    """Punto de entrada para administrar solicitudes y paquetes SAT."""

    def __init__(
        self,
        context: RequestContext | None = None,
    ) -> None:
        self.context = context or RequestContext()

    def create(
        self,
        request,
    ) -> None:
        self.context.database.initialize()
        self.context.service.create(request)

    def get(
        self,
        request_id: str,
    ):
        return self.context.service.get(
            request_id
        )

    def list(self):
        return self.context.service.list()

    def update_status(
        self,
        request_id: str,
        status,
    ) -> None:
        self.context.service.update_status(
            request_id,
            status,
        )

    def get_detail(
        self,
        request_id: str,
    ) -> DownloadRequestDetail | None:
        return self.context.service.get_detail(
            request_id
        )

    def create_package(
        self,
        package,
    ) -> None:
        self.context.database.initialize()
        self.context.package_service.create(
            package
        )

    def get_package(
        self,
        package_id: str,
    ):
        return self.context.package_service.get(
            package_id
        )

    def list_packages(
        self,
        request_id: str,
    ):
        return self.context.package_service.list_by_request(
            request_id
        )

    def update_package_status(
        self,
        package_id: str,
        status,
    ) -> None:
        self.context.package_service.update_status(
            package_id,
            status,
        )
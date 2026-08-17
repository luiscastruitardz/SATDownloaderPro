"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_manager.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from models.entities import DownloadPackage, DownloadRequest
from models.enums import DownloadStatus

from .request_context import RequestContext


class RequestManager:
    """Punto de entrada para administrar solicitudes y paquetes SAT."""

    def __init__(self) -> None:
        self.context = RequestContext()

    def create(
        self,
        request: DownloadRequest,
    ) -> None:
        self.context.database.connect()
        self.context.database.initialize()

        try:
            self.context.service.create(request)
        finally:
            self.context.database.disconnect()

    def get(
        self,
        request_id: str,
    ) -> DownloadRequest | None:
        self.context.database.connect()

        try:
            return self.context.service.get(
                request_id
            )
        finally:
            self.context.database.disconnect()

    def list(
        self,
    ) -> list[DownloadRequest]:
        self.context.database.connect()

        try:
            return self.context.service.list()
        finally:
            self.context.database.disconnect()

    def update_status(
        self,
        request_id: str,
        status: DownloadStatus,
    ) -> None:
        self.context.database.connect()

        try:
            self.context.service.update_status(
                request_id,
                status,
            )
        finally:
            self.context.database.disconnect()

    def create_package(
        self,
        package: DownloadPackage,
    ) -> None:
        self.context.database.connect()
        self.context.database.initialize()

        try:
            self.context.package_service.create(
                package
            )
        finally:
            self.context.database.disconnect()

    def get_package(
        self,
        package_id: str,
    ) -> DownloadPackage | None:
        self.context.database.connect()

        try:
            return self.context.package_service.get(
                package_id
            )
        finally:
            self.context.database.disconnect()

    def list_packages(
        self,
        request_id: str,
    ) -> list[DownloadPackage]:
        self.context.database.connect()

        try:
            return self.context.package_service.list_by_request(
                request_id
            )
        finally:
            self.context.database.disconnect()

    def update_package_status(
        self,
        package_id: str,
        status: DownloadStatus,
    ) -> None:
        self.context.database.connect()

        try:
            self.context.package_service.update_status(
                package_id,
                status,
            )
        finally:
            self.context.database.disconnect()
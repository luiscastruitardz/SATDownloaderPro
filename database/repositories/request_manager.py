"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_manager.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from models.entities import DownloadRequest

from .request_context import RequestContext


class RequestManager:
    """Punto de entrada para administrar solicitudes SAT."""

    def __init__(self) -> None:
        self.context = RequestContext()

    def create(self, request: DownloadRequest) -> None:
        self.context.database.connect()
        self.context.database.initialize()

        try:
            self.context.service.create(request)
        finally:
            self.context.database.disconnect()

    def get(self, request_id: str) -> DownloadRequest | None:
        self.context.database.connect()

        try:
            return self.context.service.get(request_id)
        finally:
            self.context.database.disconnect()

    def list(self) -> list[DownloadRequest]:
        self.context.database.connect()

        try:
            return self.context.service.list()
        finally:
            self.context.database.disconnect()
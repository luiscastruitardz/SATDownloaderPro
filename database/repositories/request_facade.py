"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_facade.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from models.entities import DownloadRequest

from .request_session import RequestSession


class RequestFacade:
    """Fachada principal para solicitudes SAT."""

    def create(self, request: DownloadRequest) -> None:
        with RequestSession() as manager:
            manager.create(request)

    def get(self, request_id: str) -> DownloadRequest | None:
        with RequestSession() as manager:
            return manager.get(request_id)

    def list(self) -> list[DownloadRequest]:
        with RequestSession() as manager:
            return manager.list()
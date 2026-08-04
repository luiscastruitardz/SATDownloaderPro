"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_service.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from database.repositories.request_repository import RequestRepository
from models.entities import DownloadRequest
from models.validators import DownloadRequestValidator


class RequestService:
    """Servicio para administrar solicitudes SAT."""

    def __init__(self, repository: RequestRepository) -> None:
        self._repository = repository

    def create(self, request: DownloadRequest) -> None:
        """
        Valida y guarda una solicitud.
        """
        DownloadRequestValidator.validate(request)
        self._repository.save(request)

    def get(self, request_id: str) -> DownloadRequest | None:
        """
        Obtiene una solicitud.
        """
        return self._repository.get_by_id(request_id)

    def list(self) -> list[DownloadRequest]:
        """
        Lista todas las solicitudes.
        """
        return self._repository.list_all()

    def update_status(
        self,
        request_id: str,
        status,
    ) -> None:
        """
        Actualiza el estado.
        """
        self._repository.update_status(
            request_id,
            status,
        )
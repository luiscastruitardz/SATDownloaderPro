"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_persistence.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from datetime import datetime

from database.repositories.request_facade import RequestFacade
from models.entities import DownloadRequest
from models.enums import DownloadStatus, RequestType
from sat.request_response import RequestResponse


class RequestPersistenceService:
    """Persiste las solicitudes SAT aceptadas."""

    def __init__(
        self,
        facade: RequestFacade | None = None,
    ) -> None:
        self._facade = facade or RequestFacade()

    def persist(
        self,
        response: RequestResponse,
    ) -> DownloadRequest:
        """Persiste una respuesta SAT exitosa."""

        if not response.success:
            raise RuntimeError(
                "No se puede persistir una solicitud no exitosa."
            )

        if not response.request_id.strip():
            raise RuntimeError(
                "La respuesta SAT no contiene IdSolicitud."
            )

        request = DownloadRequest(
            request_id=response.request_id,
            request_type=RequestType.XML,
            status=DownloadStatus.PENDING,
            created_at=datetime.now(),
        )

        self._facade.create(request)

        return request
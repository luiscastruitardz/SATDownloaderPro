from __future__ import annotations

from models.entities import (
    DownloadRequest,
    DownloadRequestDetail,
)
from models.enums import DownloadStatus

from .request_session import RequestSession


class RequestFacade:
    """Fachada principal para solicitudes SAT."""

    def create(
        self,
        request: DownloadRequest,
    ) -> None:
        with RequestSession() as manager:
            manager.create(request)

    def get(
        self,
        request_id: str,
    ) -> DownloadRequest | None:
        with RequestSession() as manager:
            return manager.get(request_id)

    def list(self) -> list[DownloadRequest]:
        with RequestSession() as manager:
            return manager.list()

    def update_status(
        self,
        request_id: str,
        status: DownloadStatus,
    ) -> None:
        with RequestSession() as manager:
            manager.update_status(
                request_id,
                status,
            )

    def get_detail(
        self,
        request_id: str,
    ) -> DownloadRequestDetail | None:
        with RequestSession() as manager:
            return manager.get_detail(
                request_id
            )
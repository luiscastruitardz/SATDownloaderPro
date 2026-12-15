from __future__ import annotations

from database.repositories.request_repository import RequestRepository
from models.entities import (
    DownloadRequest,
    DownloadRequestDetail,
)
from models.validators import DownloadRequestValidator


class RequestService:
    """Servicio para administrar solicitudes SAT."""

    def __init__(
        self,
        repository: RequestRepository,
        package_service=None,
    ) -> None:
        self._repository = repository
        self._package_service = package_service

    def create(
        self,
        request: DownloadRequest,
    ) -> None:
        DownloadRequestValidator.validate(
            request
        )
        self._repository.save(request)

    def get(
        self,
        request_id: str,
    ) -> DownloadRequest | None:
        return self._repository.get_by_id(
            request_id
        )

    def list(self) -> list[DownloadRequest]:
        return self._repository.list_all()

    def update_status(
        self,
        request_id: str,
        status,
    ) -> None:
        self._repository.update_status(
            request_id,
            status,
        )

    def get_detail(
        self,
        request_id: str,
    ) -> DownloadRequestDetail | None:
        request = self._repository.get_by_id(
            request_id
        )

        if request is None:
            return None

        packages = ()

        if self._package_service is not None:
            packages = tuple(
                self._package_service.list_by_request(
                    request_id
                )
            )

        return DownloadRequestDetail(
            request=request,
            packages=packages,
        )
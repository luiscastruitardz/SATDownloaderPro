from __future__ import annotations

from database.repositories.package_facade import PackageFacade
from database.repositories.request_facade import RequestFacade
from models.enums import DownloadStatus
from sat.request_state import RequestStateService


class PackageStateService:
    """Administra las transiciones de estado de paquetes SAT."""

    _TRANSITIONS: dict[
        DownloadStatus,
        tuple[DownloadStatus, ...],
    ] = {
        DownloadStatus.PENDING: (
            DownloadStatus.READY,
            DownloadStatus.ERROR,
        ),
        DownloadStatus.READY: (
            DownloadStatus.DOWNLOADING,
            DownloadStatus.ERROR,
        ),
        DownloadStatus.DOWNLOADING: (
            DownloadStatus.COMPLETED,
            DownloadStatus.ERROR,
        ),
        DownloadStatus.COMPLETED: (),
        DownloadStatus.ERROR: (),
    }

    def __init__(
        self,
        facade: PackageFacade | None = None,
        request_facade: RequestFacade | None = None,
    ) -> None:
        self._facade = facade or PackageFacade()
        self._request_facade = (
            request_facade or RequestFacade()
        )

    def transition(
        self,
        package_id: str,
        new_status: DownloadStatus,
    ):
        package = self._facade.get(
            package_id
        )

        if package is None:
            raise RuntimeError(
                "El paquete SAT no existe."
            )

        current_status = package.status

        allowed = self._TRANSITIONS.get(
            current_status,
            (),
        )

        if new_status not in allowed:
            raise RuntimeError(
                f"Transición de estado no permitida: "
                f"{current_status.value} -> "
                f"{new_status.value}."
            )

        self._facade.update_status(
            package_id,
            new_status,
        )

        updated_package = self._facade.get(
            package_id
        )

        if (
            updated_package is not None
            and new_status == DownloadStatus.COMPLETED
        ):
            self._complete_request_if_all_packages_are_completed(
                updated_package.request_id
            )

        return updated_package

    def _complete_request_if_all_packages_are_completed(
        self,
        request_id: str,
    ) -> None:
        packages = self._facade.list_by_request(
            request_id
        )

        if not packages:
            return

        all_completed = all(
            package.status == DownloadStatus.COMPLETED
            for package in packages
        )

        if not all_completed:
            return

        request = self._request_facade.get(
            request_id
        )

        if request is None:
            raise RuntimeError(
                "La solicitud SAT no existe."
            )

        if request.status in (
            DownloadStatus.READY,
            DownloadStatus.DOWNLOADING,
            DownloadStatus.COMPLETED,
            DownloadStatus.ERROR,
        ):
            RequestStateService(
                self._request_facade
            ).transition(
                request_id,
                DownloadStatus.COMPLETED,
            )
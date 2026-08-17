from __future__ import annotations

from database.repositories.package_facade import PackageFacade
from models.enums import DownloadStatus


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
    ) -> None:
        self._facade = facade or PackageFacade()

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

        return self._facade.get(
            package_id
        )
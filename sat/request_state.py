"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_state.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from database.repositories.request_facade import RequestFacade
from models.enums import DownloadStatus


class RequestStateService:
    """Administra las transiciones de estado de una solicitud SAT."""

    _TRANSITIONS: dict[DownloadStatus, tuple[DownloadStatus, ...]] = {
        DownloadStatus.PENDING: (
            DownloadStatus.READY,
            DownloadStatus.ERROR,
        ),
        DownloadStatus.READY: (
            DownloadStatus.DOWNLOADING,
            DownloadStatus.COMPLETED,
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
        facade: RequestFacade | None = None,
    ) -> None:
        self._facade = facade or RequestFacade()

    def transition(
        self,
        request_id: str,
        new_status: DownloadStatus,
    ):
        """Cambia el estado si la transición está permitida."""

        request = self._facade.get(request_id)

        if request is None:
            raise RuntimeError(
                "La solicitud SAT no existe."
            )

        current_status = request.status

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
            request_id,
            new_status,
        )

        return self._facade.get(request_id)
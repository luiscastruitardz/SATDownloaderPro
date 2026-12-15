"""
===============================================================================
SAT Downloader Pro
Archivo    : tests/test_request_state.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import unittest
from datetime import datetime

from models.entities import DownloadRequest
from models.enums import DownloadStatus, RequestType
from sat.request_state import RequestStateService


class FakeFacade:
    """Fachada simulada para probar estados sin SQLite."""

    def __init__(self) -> None:
        self.requests = {}

    def create(
        self,
        request: DownloadRequest,
    ) -> None:
        self.requests[request.request_id] = request

    def get(
        self,
        request_id: str,
    ) -> DownloadRequest | None:
        return self.requests.get(request_id)

    def update_status(
        self,
        request_id: str,
        status: DownloadStatus,
    ) -> None:
        self.requests[request_id].status = status


class TestRequestStateService(unittest.TestCase):
    """Pruebas de las transiciones de estado."""

    def setUp(self) -> None:
        self.facade = FakeFacade()

        self.facade.create(
            DownloadRequest(
                request_id="REQ-STATE-001",
                request_type=RequestType.XML,
                status=DownloadStatus.PENDING,
                created_at=datetime.now(),
            )
        )

        self.service = RequestStateService(
            self.facade
        )

    def test_pending_to_ready(self) -> None:
        result = self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.READY,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.READY,
        )

    def test_ready_to_downloading(self) -> None:
        self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.READY,
        )

        result = self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.DOWNLOADING,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.DOWNLOADING,
        )

    def test_downloading_to_completed(self) -> None:
        self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.READY,
        )

        self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.DOWNLOADING,
        )

        result = self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.COMPLETED,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.COMPLETED,
        )

    def test_pending_to_error(self) -> None:
        result = self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.ERROR,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.ERROR,
        )

    def test_ready_to_error(self) -> None:
        self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.READY,
        )

        result = self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.ERROR,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.ERROR,
        )

    def test_downloading_to_error(self) -> None:
        self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.READY,
        )

        self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.DOWNLOADING,
        )

        result = self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.ERROR,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.ERROR,
        )

    def test_error_is_terminal(self) -> None:
        self.service.transition(
            "REQ-STATE-001",
            DownloadStatus.ERROR,
        )

        for status in (
            DownloadStatus.READY,
            DownloadStatus.DOWNLOADING,
            DownloadStatus.COMPLETED,
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "Transición de estado no permitida",
            ):
                self.service.transition(
                    "REQ-STATE-001",
                    status,
                )

    def test_invalid_transition_is_rejected(self) -> None:
        with self.assertRaisesRegex(
            RuntimeError,
            "Transición de estado no permitida",
        ):
            self.service.transition(
                "REQ-STATE-001",
                DownloadStatus.COMPLETED,
            )

    def test_missing_request_is_rejected(self) -> None:
        with self.assertRaisesRegex(
            RuntimeError,
            "La solicitud SAT no existe",
        ):
            self.service.transition(
                "REQ-NOT-EXIST",
                DownloadStatus.READY,
            )


if __name__ == "__main__":
    unittest.main()
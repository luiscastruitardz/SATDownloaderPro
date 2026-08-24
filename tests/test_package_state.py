from __future__ import annotations

import unittest
from datetime import datetime
from uuid import uuid4

from database.repositories.package_facade import PackageFacade
from database.repositories.request_facade import RequestFacade
from models.entities import DownloadPackage, DownloadRequest
from models.enums import DownloadStatus, RequestType
from sat.package_state import PackageStateService


class TestPackageStateService(unittest.TestCase):

    def setUp(self) -> None:
        self.request_id = f"REQ-PSTATE-{uuid4().hex[:12]}"
        self.package_id = f"PKG-PSTATE-{uuid4().hex[:12]}"

        RequestFacade().create(
            DownloadRequest(
                request_id=self.request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        PackageFacade().create(
            DownloadPackage(
                package_id=self.package_id,
                request_id=self.request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        self.service = PackageStateService()

    def test_ready_to_downloading(self) -> None:
        result = self.service.transition(
            self.package_id,
            DownloadStatus.DOWNLOADING,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.DOWNLOADING,
        )

    def test_ready_to_error(self) -> None:
        result = self.service.transition(
            self.package_id,
            DownloadStatus.ERROR,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.ERROR,
        )

    def test_downloading_to_error(self) -> None:
        self.service.transition(
            self.package_id,
            DownloadStatus.DOWNLOADING,
        )

        result = self.service.transition(
            self.package_id,
            DownloadStatus.ERROR,
        )

        self.assertEqual(
            result.status,
            DownloadStatus.ERROR,
        )

    def test_error_cannot_return_to_ready(self) -> None:
        self.service.transition(
            self.package_id,
            DownloadStatus.ERROR,
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Transición de estado no permitida",
        ):
            self.service.transition(
                self.package_id,
                DownloadStatus.READY,
            )

    def test_request_does_not_complete_when_a_package_is_in_error(
        self,
    ) -> None:
        package2_id = f"PKG-PSTATE-2-{uuid4().hex[:12]}"

        PackageFacade().create(
            DownloadPackage(
                package_id=package2_id,
                request_id=self.request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        self.service.transition(
            self.package_id,
            DownloadStatus.DOWNLOADING,
        )

        self.service.transition(
            self.package_id,
            DownloadStatus.COMPLETED,
        )

        self.service.transition(
            package2_id,
            DownloadStatus.ERROR,
        )

        request = RequestFacade().get(
            self.request_id
        )

        self.assertIsNotNone(request)

        self.assertNotEqual(
            request.status,
            DownloadStatus.COMPLETED,
        )

    def test_missing_package_is_rejected(self) -> None:
        with self.assertRaisesRegex(
            RuntimeError,
            "El paquete SAT no existe",
        ):
            self.service.transition(
                "PKG-NOT-EXIST",
                DownloadStatus.ERROR,
            )


if __name__ == "__main__":
    unittest.main()
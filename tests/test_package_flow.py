"""
===============================================================================
SAT Downloader Pro
Archivo    : tests/test_package_flow.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import unittest
from datetime import datetime
from uuid import uuid4

from models.entities import DownloadPackage, DownloadRequest
from models.enums import DownloadStatus, RequestType
from sat.package_state import PackageStateService
from sat.request_state import RequestStateService
from database.repositories.package_facade import PackageFacade
from database.repositories.request_facade import RequestFacade


class TestPackageFlow(unittest.TestCase):
    """Pruebas del flujo de paquetes SAT."""

    def test_multiple_packages_are_linked_to_request(self) -> None:
        request_id = f"REQ-FLOW-{uuid4().hex[:12]}"

        request = DownloadRequest(
            request_id=request_id,
            request_type=RequestType.XML,
            status=DownloadStatus.PENDING,
            created_at=datetime.now(),
        )

        request_facade = RequestFacade()
        package_facade = PackageFacade()

        request_facade.create(request)

        RequestStateService().transition(
            request_id,
            DownloadStatus.READY,
        )

        package1 = DownloadPackage(
            package_id=f"PKG-001-{uuid4().hex[:8]}",
            request_id=request_id,
            status=DownloadStatus.READY,
            created_at=datetime.now(),
        )

        package2 = DownloadPackage(
            package_id=f"PKG-002-{uuid4().hex[:8]}",
            request_id=request_id,
            status=DownloadStatus.READY,
            created_at=datetime.now(),
        )

        package_facade.create(package1)
        package_facade.create(package2)

        packages = package_facade.list_by_request(
            request_id
        )

        self.assertEqual(
            len(packages),
            2,
        )

        self.assertEqual(
            packages[0].request_id,
            request_id,
        )

        self.assertEqual(
            packages[1].request_id,
            request_id,
        )

    def test_package_can_move_to_completed(self) -> None:
        request_id = f"REQ-COMP-{uuid4().hex[:12]}"
        package_id = f"PKG-COMP-{uuid4().hex[:12]}"

        RequestFacade().create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        PackageFacade().create(
            DownloadPackage(
                package_id=package_id,
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        PackageFacade().update_status(
            package_id,
            DownloadStatus.DOWNLOADING,
        )

        PackageFacade().update_status(
            package_id,
            DownloadStatus.COMPLETED,
        )

        package = PackageFacade().get(
            package_id
        )

        self.assertIsNotNone(package)

        self.assertEqual(
            package.status,
            DownloadStatus.COMPLETED,
        )

    def test_request_is_completed_only_when_all_packages_are_completed(
        self,
    ) -> None:
        request_id = f"REQ-ALL-{uuid4().hex[:12]}"

        RequestFacade().create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade = PackageFacade()

        package1 = DownloadPackage(
            package_id=f"PKG-ALL-1-{uuid4().hex[:8]}",
            request_id=request_id,
            status=DownloadStatus.READY,
            created_at=datetime.now(),
        )

        package2 = DownloadPackage(
            package_id=f"PKG-ALL-2-{uuid4().hex[:8]}",
            request_id=request_id,
            status=DownloadStatus.READY,
            created_at=datetime.now(),
        )

        package_facade.create(package1)
        package_facade.create(package2)

        package_facade.update_status(
            package1.package_id,
            DownloadStatus.DOWNLOADING,
        )

        package_facade.update_status(
            package1.package_id,
            DownloadStatus.COMPLETED,
        )

        request = RequestFacade().get(
            request_id
        )

        self.assertIsNotNone(request)

        self.assertNotEqual(
            request.status,
            DownloadStatus.COMPLETED,
        )
    def test_request_is_completed_when_all_packages_are_completed(
        self,
    ) -> None:
        request_id = f"REQ-DONE-{uuid4().hex[:12]}"

        RequestFacade().create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade = PackageFacade()

        package1 = DownloadPackage(
            package_id=f"PKG-DONE-1-{uuid4().hex[:8]}",
            request_id=request_id,
            status=DownloadStatus.READY,
            created_at=datetime.now(),
        )

        package2 = DownloadPackage(
            package_id=f"PKG-DONE-2-{uuid4().hex[:8]}",
            request_id=request_id,
            status=DownloadStatus.READY,
            created_at=datetime.now(),
        )

        package_facade.create(package1)
        package_facade.create(package2)

        package_state = PackageStateService()

        package_state.transition(
            package1.package_id,
            DownloadStatus.DOWNLOADING,
        )

        package_state.transition(
            package1.package_id,
            DownloadStatus.COMPLETED,
        )

        package_state.transition(
            package2.package_id,
            DownloadStatus.DOWNLOADING,
        )

        package_state.transition(
            package2.package_id,
            DownloadStatus.COMPLETED,
        )

        request = RequestFacade().get(
            request_id
        )

        self.assertIsNotNone(request)

        self.assertEqual(
            request.status,
            DownloadStatus.COMPLETED,
        )

if __name__ == "__main__":
    unittest.main()

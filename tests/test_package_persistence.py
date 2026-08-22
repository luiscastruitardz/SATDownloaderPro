from __future__ import annotations

import unittest
from datetime import datetime
from uuid import uuid4

from database.repositories.package_facade import PackageFacade
from database.repositories.request_facade import RequestFacade
from models.entities import DownloadPackage, DownloadRequest
from models.enums import DownloadStatus, RequestType


class TestPackagePersistence(unittest.TestCase):

    def test_packages_are_persisted_and_retrieved_by_request(
        self,
    ) -> None:
        request_id = f"REQ-PKG-{uuid4().hex[:12]}"

        request = DownloadRequest(
            request_id=request_id,
            request_type=RequestType.XML,
            status=DownloadStatus.READY,
            created_at=datetime.now(),
        )

        request_facade = RequestFacade()
        package_facade = PackageFacade()

        request_facade.create(request)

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

    def test_package_status_persists(self) -> None:
        request_id = f"REQ-STATUS-{uuid4().hex[:12]}"
        package_id = f"PKG-STATUS-{uuid4().hex[:12]}"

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

        package = PackageFacade().get(
            package_id
        )

        self.assertIsNotNone(package)

        self.assertEqual(
            package.status,
            DownloadStatus.DOWNLOADING,
        )

    def test_request_detail_contains_packages(
        self,
    ) -> None:
        request_id = f"REQ-DETAIL-{uuid4().hex[:12]}"
        package_id = f"PKG-DETAIL-{uuid4().hex[:12]}"

        request_facade = RequestFacade()
        package_facade = PackageFacade()

        request_facade.create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade.create(
            DownloadPackage(
                package_id=package_id,
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        detail = request_facade.get_detail(
            request_id
        )

        self.assertIsNotNone(detail)

        self.assertEqual(
            detail.request.request_id,
            request_id,
        )

        self.assertEqual(
            detail.request.status,
            DownloadStatus.READY,
        )

        self.assertEqual(
            len(detail.packages),
            1,
        )

        self.assertEqual(
            detail.packages[0].package_id,
            package_id,
        )

    def test_request_detail_is_available_from_facade(
        self,
    ) -> None:
        request_id = f"REQ-FACADE-{uuid4().hex[:12]}"
        package_id = f"PKG-FACADE-{uuid4().hex[:12]}"

        request_facade = RequestFacade()
        package_facade = PackageFacade()

        request_facade.create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade.create(
            DownloadPackage(
                package_id=package_id,
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        detail = request_facade.get_detail(
            request_id
        )

        self.assertIsNotNone(detail)

        self.assertEqual(
            detail.request.request_id,
            request_id,
        )

        self.assertEqual(
            len(detail.packages),
            1,
        )

        self.assertEqual(
            detail.packages[0].package_id,
            package_id,
        )

    def test_request_detail_reads_request_and_packages(self) -> None:
        request_id = f"REQ-DETAIL-{uuid4().hex[:12]}"

        RequestFacade().create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade = PackageFacade()

        package_facade.create(
            DownloadPackage(
                package_id=f"PKG-DETAIL-1-{uuid4().hex[:8]}",
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade.create(
            DownloadPackage(
                package_id=f"PKG-DETAIL-2-{uuid4().hex[:8]}",
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        detail = RequestFacade().get_detail(
            request_id
        )

        self.assertIsNotNone(detail)

        self.assertEqual(
            detail.request.request_id,
            request_id,
        )

        self.assertEqual(
            len(detail.packages),
            2,
        )

        self.assertEqual(
            detail.packages[0].request_id,
            request_id,
        )

        self.assertEqual(
            detail.packages[1].request_id,
            request_id,
        )

    def test_request_detail_uses_active_session(self) -> None:
        request_id = f"REQ-SESSION-{uuid4().hex[:12]}"

        request = DownloadRequest(
            request_id=request_id,
            request_type=RequestType.XML,
            status=DownloadStatus.READY,
            created_at=datetime.now(),
        )

        request_facade = RequestFacade()
        package_facade = PackageFacade()

        request_facade.create(request)

        package_facade.create(
            DownloadPackage(
                package_id=f"PKG-SESSION-{uuid4().hex[:8]}",
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        detail = request_facade.get_detail(
            request_id
        )

        self.assertIsNotNone(detail)

        self.assertEqual(
            detail.request.request_id,
            request_id,
        )

        self.assertEqual(
            len(detail.packages),
            1,
        )

    def test_downloaded_at_is_none_until_package_is_completed(
        self,
    ) -> None:
        request_id = f"REQ-DOWNLOADED-{uuid4().hex[:12]}"
        package_id = f"PKG-DOWNLOADED-{uuid4().hex[:12]}"

        request_facade = RequestFacade()
        package_facade = PackageFacade()

        request_facade.create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade.create(
            DownloadPackage(
                package_id=package_id,
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package = package_facade.get(
            package_id
        )

        self.assertIsNotNone(package)

        self.assertIsNone(
            package.downloaded_at
        )

    def test_downloaded_at_is_registered_when_package_is_completed(
        self,
    ) -> None:
        request_id = f"REQ-DOWNLOADED-AT-{uuid4().hex[:12]}"
        package_id = f"PKG-DOWNLOADED-AT-{uuid4().hex[:12]}"

        request_facade = RequestFacade()
        package_facade = PackageFacade()

        request_facade.create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade.create(
            DownloadPackage(
                package_id=package_id,
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade.update_status(
            package_id,
            DownloadStatus.DOWNLOADING,
        )

        package_facade.update_status(
            package_id,
            DownloadStatus.COMPLETED,
        )

        package = package_facade.get(
            package_id
        )

        self.assertIsNotNone(package)

        self.assertEqual(
            package.status,
            DownloadStatus.COMPLETED,
        )

        self.assertIsNotNone(
            package.downloaded_at
        )

        self.assertIsInstance(
            package.downloaded_at,
            datetime,
        )

    def test_downloaded_at_is_not_overwritten_when_package_is_completed_again(
        self,
    ) -> None:
        request_id = f"REQ-DOWNLOADED-ONCE-{uuid4().hex[:12]}"
        package_id = f"PKG-DOWNLOADED-ONCE-{uuid4().hex[:12]}"

        request_facade = RequestFacade()
        package_facade = PackageFacade()

        request_facade.create(
            DownloadRequest(
                request_id=request_id,
                request_type=RequestType.XML,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade.create(
            DownloadPackage(
                package_id=package_id,
                request_id=request_id,
                status=DownloadStatus.READY,
                created_at=datetime.now(),
            )
        )

        package_facade.update_status(
            package_id,
            DownloadStatus.DOWNLOADING,
        )

        package_facade.update_status(
            package_id,
            DownloadStatus.COMPLETED,
        )

        first_package = package_facade.get(
            package_id
        )

        self.assertIsNotNone(first_package)

        self.assertIsNotNone(
            first_package.downloaded_at
        )

        first_downloaded_at = (
            first_package.downloaded_at
        )

        package_facade.update_status(
            package_id,
            DownloadStatus.COMPLETED,
        )

        second_package = package_facade.get(
            package_id
        )

        self.assertIsNotNone(second_package)

        self.assertEqual(
            second_package.downloaded_at,
            first_downloaded_at,
        )

    def test_completed_request_and_packages_persist_after_reopen(
        self,
    ) -> None:
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from shared.paths import Paths

        request_id = f"REQ-REOPEN-{uuid4().hex[:12]}"
        package1_id = f"PKG-REOPEN-1-{uuid4().hex[:12]}"
        package2_id = f"PKG-REOPEN-2-{uuid4().hex[:12]}"

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_reopen.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            try:
                RequestFacade().create(
                    DownloadRequest(
                        request_id=request_id,
                        request_type=RequestType.XML,
                        status=DownloadStatus.READY,
                        created_at=datetime.now(),
                    )
                )

                package_facade = PackageFacade()

                package_facade.create(
                    DownloadPackage(
                        package_id=package1_id,
                        request_id=request_id,
                        status=DownloadStatus.READY,
                        created_at=datetime.now(),
                    )
                )

                package_facade.create(
                    DownloadPackage(
                        package_id=package2_id,
                        request_id=request_id,
                        status=DownloadStatus.READY,
                        created_at=datetime.now(),
                    )
                )

                from sat.package_state import PackageStateService

                package_state = PackageStateService()

                package_state.transition(
                    package1_id,
                    DownloadStatus.DOWNLOADING,
                )

                package_state.transition(
                    package1_id,
                    DownloadStatus.COMPLETED,
                )

                package_state.transition(
                    package2_id,
                    DownloadStatus.DOWNLOADING,
                )

                package_state.transition(
                    package2_id,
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

                packages = package_facade.list_by_request(
                    request_id
                )

                self.assertEqual(
                    len(packages),
                    2,
                )

                for package in packages:
                    self.assertEqual(
                        package.status,
                        DownloadStatus.COMPLETED,
                    )
                    self.assertIsNotNone(
                        package.downloaded_at
                    )
                    self.assertIsInstance(
                        package.downloaded_at,
                        datetime,
                    )

            finally:
                Paths.DATABASE_FILE = original_path
if __name__ == "__main__":
    unittest.main()
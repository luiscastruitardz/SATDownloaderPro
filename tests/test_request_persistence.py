from __future__ import annotations

import unittest
from datetime import datetime
from uuid import uuid4

from database.repositories.request_facade import RequestFacade
from models.entities import DownloadRequest
from models.enums import DownloadStatus, RequestType


class TestRequestPersistence(unittest.TestCase):

    def test_status_persists_after_reopen(self):
        facade = RequestFacade()

        request_id = f'REQ-DB-{uuid4().hex[:12]}'

        request = DownloadRequest(
            request_id=request_id,
            request_type=RequestType.XML,
            status=DownloadStatus.PENDING,
            created_at=datetime.now(),
        )

        facade.create(request)

        facade.update_status(
            request_id,
            DownloadStatus.READY,
        )

        result = facade.get(request_id)

        self.assertIsNotNone(result)
        self.assertEqual(
            result.status,
            DownloadStatus.READY,
        )

        facade.update_status(
            request_id,
            DownloadStatus.DOWNLOADING,
        )

        result = facade.get(request_id)

        self.assertEqual(
            result.status,
            DownloadStatus.DOWNLOADING,
        )

        facade.update_status(
            request_id,
            DownloadStatus.COMPLETED,
        )

        result = facade.get(request_id)

        self.assertEqual(
            result.status,
            DownloadStatus.COMPLETED,
        )


if __name__ == '__main__':
    unittest.main()

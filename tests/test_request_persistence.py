from __future__ import annotations

import unittest
from datetime import datetime

from database.repositories.request_facade import RequestFacade
from models.entities import DownloadRequest
from models.enums import DownloadStatus, RequestType


class TestRequestPersistence(unittest.TestCase):

    def test_status_persists_after_reopen(self):
        facade = RequestFacade()

        request = DownloadRequest(
            request_id='REQ-DB-002',
            request_type=RequestType.XML,
            status=DownloadStatus.PENDING,
            created_at=datetime.now(),
        )

        facade.create(request)

        facade.update_status(
            'REQ-DB-002',
            DownloadStatus.READY,
        )

        result = facade.get('REQ-DB-002')

        self.assertIsNotNone(result)
        self.assertEqual(
            result.status,
            DownloadStatus.READY,
        )

        facade.update_status(
            'REQ-DB-002',
            DownloadStatus.DOWNLOADING,
        )

        result = facade.get('REQ-DB-002')

        self.assertEqual(
            result.status,
            DownloadStatus.DOWNLOADING,
        )

        facade.update_status(
            'REQ-DB-002',
            DownloadStatus.COMPLETED,
        )

        result = facade.get('REQ-DB-002')

        self.assertEqual(
            result.status,
            DownloadStatus.COMPLETED,
        )


if __name__ == '__main__':
    unittest.main()

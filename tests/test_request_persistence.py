from __future__ import annotations

import unittest
from datetime import datetime
from uuid import uuid4

from database.repositories.request_facade import RequestFacade
from models.entities import DownloadRequest
from models.enums import DownloadStatus, RequestType


class TestRequestPersistence(unittest.TestCase):

    def test_status_persists_after_reopen(self) -> None:
        request_id = f"REQ-DB-{uuid4().hex[:12]}"

        request = DownloadRequest(
            request_id=request_id,
            request_type=RequestType.XML,
            status=DownloadStatus.PENDING,
            created_at=datetime.now(),
        )

        facade = RequestFacade()

        facade.create(request)

        facade.update_status(
            request_id,
            DownloadStatus.READY,
        )

        reopened = RequestFacade().get(
            request_id
        )

        self.assertIsNotNone(reopened)

        self.assertEqual(
            reopened.status,
            DownloadStatus.READY,
        )

def test_requests_are_listed_most_recent_first(
    self,
) -> None:
    older_id = f"REQ-OLD-{uuid4().hex[:12]}"
    newer_id = f"REQ-NEW-{uuid4().hex[:12]}"

    facade = RequestFacade()

    facade.create(
        DownloadRequest(
            request_id=older_id,
            request_type=RequestType.XML,
            status=DownloadStatus.COMPLETED,
            created_at=datetime(
                2026,
                1,
                1,
                10,
                0,
            ),
        )
    )

    facade.create(
        DownloadRequest(
            request_id=newer_id,
            request_type=RequestType.XML,
            status=DownloadStatus.READY,
            created_at=datetime(
                2026,
                1,
                2,
                10,
                0,
            ),
        )
    )

    requests = facade.list()

    own_requests = [
        request
        for request in requests
        if request.request_id in {
            older_id,
            newer_id,
        }
    ]

    self.assertEqual(
        len(own_requests),
        2,
    )

    self.assertEqual(
        own_requests[0].request_id,
        older_id,
    )

    self.assertEqual(
        own_requests[1].request_id,
        newer_id,
    )
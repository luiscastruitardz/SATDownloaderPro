from datetime import datetime

from database.database import DatabaseManager
from database.repositories.download_request_repository import (
    DownloadRequestRepository,
)
from models.entities import DownloadRequest
from models.enums import DownloadStatus, RequestType


def main() -> None:

    db = DatabaseManager()

    db.connect()

    db.initialize()

    repo = DownloadRequestRepository(db)

    request = DownloadRequest(
        request_id="ABC123",
        request_type=RequestType.XML,
        status=DownloadStatus.PENDING,
        created_at=datetime.now(),
    )

    repo.save(request)

    loaded = repo.get_by_id("ABC123")

    print(loaded.request_id)

    db.disconnect()


if __name__ == "__main__":
    main()
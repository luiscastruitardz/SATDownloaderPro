from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from models.enums import DownloadStatus, RequestType


@dataclass(slots=True)
class DownloadRequest:
    request_id: str
    request_type: RequestType
    status: DownloadStatus
    created_at: datetime


@dataclass(slots=True)
class DownloadPackage:
    package_id: str
    request_id: str
    status: DownloadStatus
    created_at: datetime
    downloaded_at: datetime | None = None


@dataclass(slots=True)
class DownloadRequestDetail:
    request: DownloadRequest
    packages: tuple[DownloadPackage, ...]
"""
===============================================================================
SAT Downloader Pro
Archivo    : models/entities.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from models.enums import DownloadStatus, RequestType


@dataclass(slots=True)
class DownloadRequest:
    """Representa una solicitud de descarga al SAT."""

    request_id: str
    request_type: RequestType
    status: DownloadStatus
    created_at: datetime
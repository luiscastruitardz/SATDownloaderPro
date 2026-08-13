"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/sat_workflow.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.download_service import SatDownloadService
from sat.request_service import SatRequestService
from sat.verify_service import SatVerifyService


class SatWorkflow:
    """Coordina el flujo de solicitud, consulta y descarga."""

    def __init__(self) -> None:
        self.requests = SatRequestService()
        self.verify = SatVerifyService()
        self.downloads = SatDownloadService()
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/sat_workflow.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from sat.download_service import SatDownloadService
from sat.request_service import SatRequestService
from sat.verify_service import SatVerifyService


class SatWorkflow:
    """Coordina solicitud, consulta y descarga."""

    def __init__(self) -> None:
        self.requests = SatRequestService()
        self.verify = SatVerifyService()
        self.downloads = SatDownloadService()

    def build_request(self, parameters) -> str:
        return self.requests.build_request(parameters)

    def build_verify_request(self, request_id: str) -> str:
        return self.verify.build_request(request_id)

    def build_download_request(self, package_id: str) -> str:
        return self.downloads.build_request(package_id)
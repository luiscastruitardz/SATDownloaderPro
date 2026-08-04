"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_manager.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class DownloadResult:
    """Resultado de la descarga."""

    package_id: str
    downloaded: bool
    file_name: str


class DownloadManager:
    """Administrador de descarga de paquetes SAT."""

    def download(
        self,
        package_id: str,
    ) -> DownloadResult:

        return DownloadResult(
            package_id=package_id,
            downloaded=True,
            file_name=f"{package_id}.zip",
        )
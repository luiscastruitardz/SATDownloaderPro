"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_manager.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from shared.paths import Paths


@dataclass(slots=True)
class DownloadResult:
    """Resultado de la descarga."""

    package_id: str
    downloaded: bool
    file_path: Path


class DownloadManager:
    """Administrador de descarga de paquetes SAT."""

    def download(
        self,
        package_id: str,
        content: bytes | None = None,
    ) -> DownloadResult:
        """Guarda localmente el contenido del paquete."""

        file_path = (
            Paths.DOWNLOADS
            / f"{package_id}.zip"
        )

        if content is None:
            file_path.touch(exist_ok=True)
        else:
            file_path.write_bytes(content)

        return DownloadResult(
            package_id=package_id,
            downloaded=True,
            file_path=file_path,
        )
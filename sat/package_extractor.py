"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/package_extractor.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from pathlib import Path
from zipfile import BadZipFile, ZipFile

from shared.constants import Constants
from shared.paths import Paths


class PackageExtractor:
    """Extrae archivos XML contenidos en paquetes SAT."""

    def extract(
        self,
        package_id: str,
    ) -> list[Path]:
        """Extrae los XML de un paquete SAT."""

        if not package_id.strip():
            raise ValueError(
                "El package_id es obligatorio."
            )

        zip_path = (
            Paths.DOWNLOADS
            / f"{package_id}{Constants.ZIP_EXTENSION}"
        )

        if not zip_path.exists():
            raise RuntimeError(
                "El paquete SAT no existe."
            )

        if not zip_path.is_file():
            raise RuntimeError(
                "El paquete SAT no es un archivo válido."
            )

        destination = (
            Paths.XML
            / package_id
        )

        destination.mkdir(
            parents=True,
            exist_ok=True,
        )

        try:
            with ZipFile(zip_path, "r") as archive:
                members = [
                    member
                    for member in archive.infolist()
                    if (
                        not member.is_dir()
                        and Path(member.filename).suffix.lower()
                        == Constants.XML_EXTENSION
                    )
                ]

                extracted: list[Path] = []

                for member in members:
                    filename = Path(
                        member.filename
                    ).name

                    if not filename:
                        continue

                    target = destination / filename

                    with archive.open(member, "r") as source:
                        target.write_bytes(
                            source.read()
                        )

                    extracted.append(target)

                return extracted

        except BadZipFile as exc:
            raise RuntimeError(
                "El paquete SAT no es un ZIP válido."
            ) from exc
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/xml_validator.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path


class XmlValidator:
    """Valida que un archivo sea XML bien formado."""

    def validate(
        self,
        xml_path: Path,
    ) -> None:
        """Valida la estructura básica de un archivo XML."""

        if not xml_path.exists():
            raise RuntimeError(
                "El archivo XML no existe."
            )

        if not xml_path.is_file():
            raise RuntimeError(
                "El archivo XML no es un archivo válido."
            )

        if xml_path.stat().st_size == 0:
            raise RuntimeError(
                "El archivo XML está vacío."
            )

        try:
            ET.parse(
                xml_path
            )
        except ET.ParseError as exc:
            raise RuntimeError(
                "El archivo XML no es válido."
            ) from exc
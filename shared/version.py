"""
===============================================================================
SAT Downloader Pro
Archivo    : shared/version.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Información oficial de versión del sistema.
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Version:
    """Información oficial del producto."""

    name: str = "SAT Downloader Pro"
    version: str = "1.0.0"
    build: str = "2026.08.04"
    company: str = "CIGSA"
    author: str = "Luis Castruita"
    copyright: str = "© 2026 CIGSA"


APP = Version()
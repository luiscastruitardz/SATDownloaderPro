"""
===============================================================================
SAT Downloader Pro
Archivo    : shared/paths.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Administrador oficial de rutas del proyecto.

Responsabilidades:
    - Definir rutas oficiales.
    - Crear estructura de carpetas.
    - Preparar el entorno de ejecución.
===============================================================================
"""

from __future__ import annotations

from pathlib import Path


class Paths:
    """
    Administrador oficial de rutas del proyecto.
    """

    # -------------------------------------------------------------------------
    # Raíz del proyecto
    # -------------------------------------------------------------------------

    ROOT = Path(__file__).resolve().parent.parent

    # -------------------------------------------------------------------------
    # Directorios principales
    # -------------------------------------------------------------------------

    CONFIG = ROOT / "config"

    DATA = ROOT / "data"

    CACHE = DATA / "cache"

    DATABASE = ROOT / "database"

    DOWNLOADS = ROOT / "downloads"

    LOGS = ROOT / "logs"

    RESOURCES = ROOT / "resources"

    CERTIFICATES = ROOT / "certificados"

    DOCS = ROOT / "docs"

    XML = ROOT / "data_xml"

    # -------------------------------------------------------------------------
    # Archivos principales
    # -------------------------------------------------------------------------

    CONFIG_FILE = DATA / "config.json"

    DATABASE_FILE = DATA / "SATDownloader.db"

    LOG_FILE = LOGS / "satdownloader.log"

    # -------------------------------------------------------------------------
    # Utilidades
    # -------------------------------------------------------------------------

    @classmethod
    def create_directories(cls) -> None:
        """
        Crea automáticamente todos los directorios necesarios.
        """

        directories = (
            cls.CONFIG,
            cls.DATA,
            cls.CACHE,
            cls.DOWNLOADS,
            cls.LOGS,
            cls.RESOURCES,
            cls.CERTIFICATES,
            cls.DOCS,
            cls.XML,
        )

        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)
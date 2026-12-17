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

import os
import sys
from pathlib import Path


def _data_root() -> Path:
    """
    Donde viven los datos (configuración, registro, bitácoras, paquetes).
    En el proyecto, la carpeta del proyecto; instalada como .exe, la carpeta
    del usuario de Windows (%LOCALAPPDATA%\\SATDownloaderPro), porque la
    carpeta del programa puede ser de solo lectura.
    """

    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "SATDownloaderPro"
    return Path(__file__).resolve().parent.parent


class Paths:
    """
    Administrador oficial de rutas del proyecto.
    """

    # -------------------------------------------------------------------------
    # Raíz del proyecto
    # -------------------------------------------------------------------------

    ROOT = Path(__file__).resolve().parent.parent

    HOME = _data_root()

    # -------------------------------------------------------------------------
    # Directorios principales
    # -------------------------------------------------------------------------

    CONFIG = HOME / "config"

    DATA = HOME / "data"

    CACHE = DATA / "cache"

    DATABASE = HOME / "database"

    DOWNLOADS = HOME / "downloads"

    LOGS = HOME / "logs"

    RESOURCES = ROOT / "resources"

    CERTIFICATES = HOME / "certificados"

    DOCS = ROOT / "docs"

    XML = HOME / "data_xml"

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
"""
===============================================================================
SAT Downloader Pro
Archivo    : shared/constants.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Constantes globales del sistema.

Responsabilidades:
    - Configuración general.
    - Configuración de SQLite.
    - Configuración del SAT.
    - Configuración de logs.
    - Extensiones de archivos.
    - Formatos oficiales.

===============================================================================
"""

from __future__ import annotations

class Constants:
    """
    Constantes globales de SATDownloaderPro.

    Todas las constantes del proyecto deberán declararse aquí.
    """

    # =========================================================================
    # INFORMACIÓN DEL SISTEMA
    # =========================================================================

    APP_NAME: str = "SAT Downloader Pro"

    APP_VERSION: str = "1.0.0"

    COMPANY: str = "CIGSA"

    AUTHOR: str = "Luis Castruita"

    # =========================================================================
    # SAT
    # =========================================================================

    SAT_BASE_URL: str = (
        "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx"
    )

    DEFAULT_TIMEOUT: int = 30

    VERIFY_INTERVAL: int = 15

    MAX_VERIFY_ATTEMPTS: int = 60

    TOKEN_REFRESH_MINUTES: int = 4

    # =========================================================================
    # SQLITE
    # =========================================================================

    SQLITE_TIMEOUT: int = 30

    SQLITE_FOREIGN_KEYS: bool = True

    SQLITE_JOURNAL_MODE: str = "WAL"

    SQLITE_SYNCHRONOUS: str = "NORMAL"

    DATABASE_VERSION: int = 1

    # =========================================================================
    # FORMATOS
    # =========================================================================

    DATE_FORMAT: str = "%d/%m/%Y"

    TIME_FORMAT: str = "%H:%M:%S"

    DATETIME_FORMAT: str = "%d/%m/%Y %H:%M:%S"

    # =========================================================================
    # ARCHIVOS
    # =========================================================================

    XML_EXTENSION: str = ".xml"

    ZIP_EXTENSION: str = ".zip"

    TXT_EXTENSION: str = ".txt"

    SQLITE_EXTENSION: str = ".db"

    # =========================================================================
    # LOGGING
    # =========================================================================

    LOG_FORMAT: str = (
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    )

    LOG_DATE_FORMAT: str = "%Y-%m-%d %H:%M:%S"
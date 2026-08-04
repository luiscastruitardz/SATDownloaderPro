"""
===============================================================================
SAT Downloader Pro
Archivo    : database/schema.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations


class DatabaseSchema:
    """Esquema oficial de la base de datos."""

    TABLES: tuple[str, ...] = (

        """
        CREATE TABLE IF NOT EXISTS system_info
        (
            id INTEGER PRIMARY KEY CHECK(id = 1),
            database_version INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        """,

        """
        CREATE TABLE IF NOT EXISTS download_requests
        (
            request_id TEXT PRIMARY KEY,
            request_type TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """,

    )
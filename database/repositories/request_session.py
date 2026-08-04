"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_session.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from .request_manager import RequestManager


class RequestSession:
    """Sesión de trabajo para solicitudes SAT."""

    def __init__(self) -> None:
        self.manager = RequestManager()

    def __enter__(self) -> RequestManager:
        return self.manager

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        return None
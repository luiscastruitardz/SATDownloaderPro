"""
===============================================================================
SAT Downloader Pro
Archivo    : database/repositories/request_session.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from .request_manager import RequestManager
from .unit_of_work import UnitOfWork


class RequestSession:
    """Sesión transaccional de trabajo para solicitudes SAT."""

    def __init__(self) -> None:
        self.manager = RequestManager()
        self.unit_of_work = UnitOfWork(
            self.manager.context.database
        )

    def __enter__(self) -> RequestManager:
        try:
            self.unit_of_work.__enter__()
            self.manager.context.database.initialize()
            return self.manager

        except Exception:
            self.unit_of_work.__exit__(
                Exception,
                None,
                None,
            )
            raise

    def __exit__(
        self,
        exc_type,
        exc_val,
        exc_tb,
    ) -> None:
        self.unit_of_work.__exit__(
            exc_type,
            exc_val,
            exc_tb,
        )
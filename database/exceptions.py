"""
===============================================================================
SAT Downloader Pro
Archivo    : database/exceptions.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations


class DatabaseError(Exception):
    """Excepción base de la capa de base de datos."""


class DatabaseConnectionError(DatabaseError):
    """Error al abrir o cerrar la conexión."""


class DatabaseExecutionError(DatabaseError):
    """Error al ejecutar una sentencia SQL."""


class DatabaseTransactionError(DatabaseError):
    """Error durante una transacción."""
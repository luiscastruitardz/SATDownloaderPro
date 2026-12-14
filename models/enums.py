"""
===============================================================================
SAT Downloader Pro
Archivo    : models/enums.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from enum import Enum


class DownloadStatus(str, Enum):
    """Estado de una solicitud de descarga."""

    PENDING = "PENDING"
    READY = "READY"
    DOWNLOADING = "DOWNLOADING"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"


class RequestType(str, Enum):
    """Tipo de solicitud SAT."""

    XML = "XML"
    METADATA = "METADATA"


class DocumentType(str, Enum):
    """Tipo de CFDI."""

    INGRESO = "I"
    EGRESO = "E"
    TRASLADO = "T"
    NOMINA = "N"
    PAGO = "P"


class DownloadDirection(str, Enum):
    """Comprobantes emitidos o recibidos por el RFC solicitante."""

    ISSUED = "EMITIDOS"
    RECEIVED = "RECIBIDOS"


class DocumentStatus(str, Enum):
    """Estado del comprobante que se solicita (EstadoComprobante)."""

    ALL = "Todos"
    ACTIVE = "Vigente"
    CANCELLED = "Cancelado"

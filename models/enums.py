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


class SatRequestState(str, Enum):
    """Estado de una solicitud de descarga masiva en el flujo automático."""

    PENDING = "PENDING"
    """El SAT la aceptó y la está procesando."""

    STALLED = "STALLED"
    """Lleva demasiado tiempo en proceso; conviene pedirla con otro periodo."""

    READY = "READY"
    """El SAT terminó; hay paquetes por descargar."""

    DOWNLOADED = "DOWNLOADED"
    """Todos los paquetes se descargaron y se ordenaron."""

    EMPTY = "EMPTY"
    """El SAT no encontró comprobantes para el periodo."""

    FAILED = "FAILED"
    """El SAT la rechazó, venció o nunca terminó."""

    CANCELLED = "CANCELLED"
    """El usuario la canceló: la app ya no la revisa ni la descarga."""

    @property
    def label(self) -> str:
        return _STATE_LABELS[self]

    @property
    def is_open(self) -> bool:
        """Todavía hay algo que hacer con el SAT (verificar o descargar)."""
        return self in (
            SatRequestState.PENDING,
            SatRequestState.STALLED,
            SatRequestState.READY,
        )


_STATE_LABELS = {
    SatRequestState.PENDING: "En proceso en el SAT",
    SatRequestState.STALLED: "Atorada",
    SatRequestState.READY: "Lista para descargar",
    SatRequestState.DOWNLOADED: "Descargada",
    SatRequestState.EMPTY: "Sin información",
    SatRequestState.FAILED: "Rechazada",
    SatRequestState.CANCELLED: "Cancelada",
}


class PackageState(str, Enum):
    """Estado de un paquete del SAT en el flujo automático."""

    PENDING = "PENDING"
    DOWNLOADED = "DOWNLOADED"
    FAILED = "FAILED"

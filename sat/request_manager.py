"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_manager.py
Versión    : 2.0.0
Autor      : Luis Castruita

Descripción:
    Parámetros y validación de una solicitud de descarga masiva (v1.5):
    emitidos, recibidos o por folio (UUID).
===============================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from models.enums import (
    DocumentStatus,
    DocumentType,
    DownloadDirection,
    RequestType,
)

_RFC_PATTERN = re.compile(r"^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$")
_UUID_PATTERN = re.compile(
    r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$"
)

SAT_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


@dataclass(slots=True)
class DownloadParameters:
    """Parámetros de una solicitud de descarga por periodo."""

    rfc: str
    """RFC del solicitante (el de la e.firma)."""

    start: datetime
    end: datetime
    direction: DownloadDirection
    request_type: RequestType = RequestType.XML
    document_type: DocumentType | None = None
    document_status: DocumentStatus = DocumentStatus.ALL
    counterparts: list[str] = field(default_factory=list)
    """
    Emitidos: RFC receptores a filtrar (opcional).
    Recibidos: RFC emisor a filtrar (solo se usa el primero).
    """

    third_party_rfc: str = ""
    """RfcACuentaTerceros (opcional)."""


@dataclass(slots=True)
class FolioParameters:
    """Solicitud de un solo comprobante por su folio fiscal (UUID)."""

    rfc: str
    uuid: str


def normalize_rfc(value: str) -> str:
    return (value or "").strip().upper()


def is_valid_rfc(value: str) -> bool:
    return bool(_RFC_PATTERN.match(normalize_rfc(value)))


class RequestManager:
    """Valida solicitudes y las traduce a los atributos que pide el SAT."""

    def create_request(
        self,
        parameters: DownloadParameters,
    ) -> DownloadParameters:
        """Valida y devuelve los parámetros normalizados."""

        self._validate(parameters)
        parameters.rfc = normalize_rfc(parameters.rfc)
        parameters.counterparts = [
            normalize_rfc(value)
            for value in parameters.counterparts
            if value.strip()
        ]
        parameters.third_party_rfc = normalize_rfc(
            parameters.third_party_rfc
        )

        # El SAT rechaza XML recibidos que incluyan cancelados.
        if (
            parameters.direction is DownloadDirection.RECEIVED
            and parameters.request_type is RequestType.XML
        ):
            parameters.document_status = DocumentStatus.ACTIVE

        return parameters

    def operation(self, parameters: DownloadParameters) -> str:
        """Nombre de la operación SOAP."""

        if parameters.direction is DownloadDirection.ISSUED:
            return "SolicitaDescargaEmitidos"

        return "SolicitaDescargaRecibidos"

    def attributes(
        self,
        parameters: DownloadParameters,
    ) -> dict[str, str]:
        """Atributos del nodo <des:solicitud>."""

        issued = parameters.direction is DownloadDirection.ISSUED

        attributes = {
            "RfcSolicitante": parameters.rfc,
            "FechaInicial": parameters.start.strftime(SAT_DATE_FORMAT),
            "FechaFinal": parameters.end.strftime(SAT_DATE_FORMAT),
            "TipoSolicitud": (
                "CFDI"
                if parameters.request_type is RequestType.XML
                else "Metadata"
            ),
            "TipoComprobante": (
                parameters.document_type.value
                if parameters.document_type
                else ""
            ),
            "EstadoComprobante": parameters.document_status.value,
            "RfcACuentaTerceros": parameters.third_party_rfc,
        }

        if issued:
            attributes["RfcEmisor"] = parameters.rfc
        else:
            attributes["RfcReceptor"] = parameters.rfc
            attributes["RfcEmisor"] = (
                parameters.counterparts[0]
                if parameters.counterparts
                else ""
            )

        return attributes

    def lists(
        self,
        parameters: DownloadParameters,
    ) -> dict[str, tuple[str, list[str]]]:
        """Listas hijas de <des:solicitud> (solo emitidos)."""

        if (
            parameters.direction is DownloadDirection.ISSUED
            and parameters.counterparts
        ):
            return {
                "RfcReceptores": (
                    "RfcReceptor",
                    list(parameters.counterparts),
                )
            }

        return {}

    def validate_folio(self, parameters: FolioParameters) -> FolioParameters:
        parameters.rfc = normalize_rfc(parameters.rfc)
        parameters.uuid = (parameters.uuid or "").strip().upper()

        if not is_valid_rfc(parameters.rfc):
            raise ValueError(f"RFC solicitante inválido: {parameters.rfc}")

        if not _UUID_PATTERN.match(parameters.uuid):
            raise ValueError(f"Folio fiscal (UUID) inválido: {parameters.uuid}")

        return parameters

    def _validate(
        self,
        parameters: DownloadParameters,
    ) -> None:
        if not isinstance(parameters.direction, DownloadDirection):
            raise TypeError("direction debe ser un DownloadDirection.")

        if not isinstance(parameters.request_type, RequestType):
            raise TypeError("request_type debe ser un RequestType.")

        if parameters.document_type is not None and not isinstance(
            parameters.document_type,
            DocumentType,
        ):
            raise TypeError("document_type debe ser un DocumentType.")

        if not is_valid_rfc(parameters.rfc):
            raise ValueError(
                f"RFC solicitante inválido: {parameters.rfc}"
            )

        for value in parameters.counterparts:
            if value.strip() and not is_valid_rfc(value):
                raise ValueError(f"RFC inválido: {value}")

        if not isinstance(parameters.start, datetime) or not isinstance(
            parameters.end,
            datetime,
        ):
            raise TypeError("start y end deben ser fechas (datetime).")

        if parameters.start >= parameters.end:
            raise ValueError(
                "La fecha inicial debe ser anterior a la fecha final."
            )

        if (
            parameters.direction is DownloadDirection.RECEIVED
            and parameters.request_type is RequestType.XML
            and parameters.document_status is DocumentStatus.CANCELLED
        ):
            raise ValueError(
                "El SAT no permite descargar XML de recibidos cancelados; "
                "use Metadata para consultarlos."
            )

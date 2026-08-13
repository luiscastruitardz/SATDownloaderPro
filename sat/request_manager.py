"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/request_manager.py
Versión    : 1.1.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass

from models.enums import DocumentType


@dataclass(slots=True)
class DownloadParameters:
    """Parámetros para una solicitud de descarga SAT."""

    document_type: DocumentType
    start_date: str
    end_date: str
    rfc_emisor: str = ""
    rfc_receptor: str = ""


class RequestManager:
    """Administra la creación de solicitudes SAT."""

    def create_request(
        self,
        parameters: DownloadParameters,
    ) -> DownloadParameters:
        """Valida y devuelve los parámetros de la solicitud."""

        self._validate(parameters)

        return parameters

    def _validate(
        self,
        parameters: DownloadParameters,
    ) -> None:
        """Valida los datos mínimos de la solicitud."""

        if not isinstance(
            parameters.document_type,
            DocumentType,
        ):
            raise TypeError(
                "document_type debe ser un DocumentType."
            )

        if not parameters.start_date:
            raise ValueError(
                "start_date es obligatorio."
            )

        if not parameters.end_date:
            raise ValueError(
                "end_date es obligatorio."
            )

        if parameters.start_date > parameters.end_date:
            raise ValueError(
                "start_date no puede ser mayor que end_date."
            )

        if not parameters.rfc_emisor and not parameters.rfc_receptor:
            raise ValueError(
                "Debe especificarse RFC emisor o RFC receptor."
            )
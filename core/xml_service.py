"""
===============================================================================
SAT Downloader Pro
Archivo    : core/xml_service.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Dónde está cada cosa para validar los XML de una empresa: la carpeta de
    descargas, el Excel de Bancos, las listas 69-B y lo aceptado. Lo usan la
    ventana y la descarga automática.
===============================================================================
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QStandardPaths

from core.workspace import Workspace
from reports import bank_book, xml_review


def documents() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home())


def accepted(rfc: str) -> xml_review.Accepted:
    return xml_review.Accepted(documents() / "SATDownloaderPro" / "Validación" / rfc)


def cache(workspace: Workspace) -> xml_review.Cache:
    return xml_review.Cache(workspace.database_file.parent / "validacion.db")


def review(
    workspace: Workspace, rfc: str, side: str, year: int, since: float | None = None, progress: Callable[[str], None] = lambda _: None,
) -> xml_review.Review:
    """Los XML de la empresa en el año, con su estatus. Puede tardar: no llamar desde la ventana."""

    company = next((item.name for item in workspace.credentials().list() if item.rfc == rfc), "")
    books = [bank_book.find(documents() / "EMPRESAS", company, one) for one in (year, year + 1)] if side == xml_review.RECEIVED else []
    return xml_review.load(
        workspace.cfdi_folder, rfc, side, year, cache(workspace), accepted(rfc), [path for path in dict.fromkeys(books) if path],
        documents() / "SATDownloaderPro" / "Listas SAT", since=since, progress=progress,
    )


def news(workspace: Workspace, rfc: str, since: float, progress: Callable[[str], None] = lambda _: None) -> tuple[str, bool]:
    """
    Resultado de los XML recibidos desde esa hora y si hay algo por atender.
    El texto queda vacío si no llegó ninguno.
    """

    years = xml_review.years_since(workspace.cfdi_folder / xml_review.RECEIVED / rfc, since)
    found = [row for year in years for row in review(workspace, rfc, xml_review.RECEIVED, year, since, progress).rows if row.is_new]
    if not found:
        return "", False
    visor = xml_review.visor_notice(found)
    return (f"{len(found):,} XML nuevos validados: {xml_review.summary(found)}." + (f" {visor}" if visor else ""),
            any(row.alert for row in found))


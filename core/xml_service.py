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

from core import consultation, stray_files
from core.workspace import Workspace
from reports import bank_book, xml_review


def accepted(workspace: Workspace, rfc: str) -> xml_review.Accepted:
    return xml_review.Accepted(consultation.saved(workspace, consultation.documents() / "SATDownloaderPro" / "Validación" / rfc))


def cache(workspace: Workspace) -> xml_review.Cache:
    return xml_review.Cache(workspace.database_file.parent / "validacion.db")


def review(
    workspace: Workspace, rfc: str, side: str, year: int, since: float | None = None, progress: Callable[[str], None] = lambda _: None,
    tidy: bool = False,
) -> xml_review.Review:
    """
    Los XML de la empresa en el año, con su estatus. Puede tardar: no llamar
    desde la ventana. «tidy» aparta de Recibidos los emitidos y las copias;
    los equipos de pólizas nunca lo hacen.
    """

    base = workspace.cfdi_folder
    clean = (lambda files: stray_files.tidy(base, rfc, files)) if tidy and not consultation.only_reads(workspace) else None

    company = next((item.name for item in workspace.credentials().list() if item.rfc == rfc), "")
    books = [bank_book.find(consultation.books(workspace), company, one) for one in (year, year + 1)] if side == xml_review.RECEIVED else []
    return xml_review.load(
        base, rfc, side, year, cache(workspace), accepted(workspace, rfc), [path for path in dict.fromkeys(books) if path],
        consultation.documents() / "SATDownloaderPro" / "Listas SAT", since=since, progress=progress, tidy=clean,
    )


def news(workspace: Workspace, rfc: str, since: float, progress: Callable[[str], None] = lambda _: None) -> tuple[str, bool]:
    """
    Resultado de los XML recibidos desde esa hora y si hay algo por atender.
    El texto queda vacío si no llegó ninguno ni se apartó nada.
    """

    years = xml_review.years_since(workspace.cfdi_folder / xml_review.RECEIVED / rfc, since)
    reviews = [review(workspace, rfc, xml_review.RECEIVED, year, since, progress, tidy=True) for year in years]
    moved = [f"Se apartaron {one.moved}." for one in reviews if one.moved]
    found = [row for one in reviews for row in one.rows if row.is_new]
    if not found:
        return " ".join(moved), bool(moved)
    visor = xml_review.visor_notice(found)
    return (" ".join([f"{len(found):,} XML nuevos validados: {xml_review.summary(found)}.", *([visor] if visor else []), *moved]),
            bool(moved) or any(row.alert for row in found))


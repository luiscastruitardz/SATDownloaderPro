"""
===============================================================================
SAT Downloader Pro
Archivo    : core/consultation.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    La información del administrador que consultan los equipos de pólizas.

    En el equipo del administrador se copia a la carpeta Consulta, dentro de
    la carpeta de XML, solo si esa carpeta existe:

        Consulta\\EMPRESAS\\<empresa>\\BANCOS\\BANCOS <año> <empresa>.xlsx
        Consulta\\DIOT, Impuestos y Validación\\<RFC>\\…  (lo aplicado, las
            declaraciones cargadas, lo marcado y lo autorizado)
        Consulta\\RecibidosMetadata y EmitidosMetadata\\<RFC>\\*.txt

    De los recibos de nómina la metadata trae a quién y cuánto se pagó: se
    copian sin esos datos, solo con lo que hace falta para saber si están
    cancelados. Los equipos de pólizas leen de ahí y no escriben.
===============================================================================
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QStandardPaths

from core.workspace import Workspace
from reports import bank_book
from reports.metadata_excel import SEPARATOR, read_metadata
from reports.missing_xml import DIRECTIONS, SHARED

BOOKS = "EMPRESAS"
SECTIONS = ("DIOT", "Impuestos", "Validación")
"""Carpetas de Documentos\\SATDownloaderPro de las que se copia lo guardado, no los Excel."""

NOT_PAYROLL = {"I", "E", "P", "T"}
PAYROLL_COLUMNS = {"Uuid", "RfcEmisor", "NombreEmisor", "FechaEmision", "FechaCertificacionSat", "EfectoComprobante", "Estatus",
                   "FechaCancelacion"}
"""Lo único que se copia de un recibo de nómina."""


def documents() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home())


def folder(workspace: Workspace) -> Path:
    return workspace.cfdi_folder / SHARED


# ----------------------------------------------------------------------
# De dónde se lee
# ----------------------------------------------------------------------


def only_reads(ctx) -> bool:
    """¿Es un equipo de pólizas? Consulta lo del administrador y no lo modifica."""

    return bool(getattr(getattr(ctx, "profile", None), "restricted", False))


def books(workspace: Workspace) -> Path:
    """Carpeta con los Excel de Bancos de las empresas."""

    return folder(workspace) / BOOKS if only_reads(workspace) else documents() / BOOKS


def saved(owner, own: Path) -> Path:
    """
    De dónde leer lo guardado de una empresa: su carpeta (…\\DIOT\\<RFC>), o
    la misma dentro de Consulta en los equipos de pólizas. «owner» es el
    contexto de la ventana o el Workspace.
    """

    if not only_reads(owner):
        return own
    return folder(getattr(owner, "workspace", owner)) / own.parent.name / own.name


# ----------------------------------------------------------------------
# Copiar para consulta
# ----------------------------------------------------------------------


def active(workspace: Workspace) -> bool:
    return not only_reads(workspace) and folder(workspace).is_dir()


def publish(workspace: Workspace) -> list[str]:
    """
    Copia lo que cambió. Devuelve los archivos que no se pudieron copiar, por
    ejemplo porque alguien los está leyendo: se intentan la siguiente vez.
    """

    if not active(workspace):
        return []
    target, problems = folder(workspace), []

    def update(source: Path, copy: Path, write: Callable[[Path, Path], None] = shutil.copyfile) -> None:
        try:
            _update(source, copy, write)
        except (OSError, ValueError) as error:
            problems.append(f"{source.name}: {error}")

    for company in workspace.credentials().list():
        for book in bank_book.books(documents() / BOOKS, company.name).values():
            update(book, target / BOOKS / book.parent.parent.name / book.parent.name / book.name)
        for section in SECTIONS:
            own, shared = documents() / "SATDownloaderPro" / section / company.rfc, target / section / company.rfc
            current = {path.relative_to(own) for path in own.rglob("*.json")}
            for name in current:
                update(own / name, shared / name)
            for copy in list(shared.rglob("*.json")):
                if copy.relative_to(shared) not in current:  # por ejemplo, una declaración que se quitó
                    try:
                        copy.unlink()
                    except OSError as error:
                        problems.append(f"{copy.name}: {error}")
        for side in DIRECTIONS:
            own = workspace.cfdi_folder / f"{side}Metadata" / company.rfc
            for path in own.rglob("*.txt"):
                update(path, target / own.parent.name / company.rfc / path.relative_to(own), _without_wages)
    return problems


def _update(source: Path, copy: Path, write: Callable[[Path, Path], None]) -> None:
    """Copia el archivo si cambió. Conserva su fecha, que dice de cuándo es la información."""

    before = source.stat()
    if copy.exists() and copy.stat().st_mtime_ns == before.st_mtime_ns:
        return
    copy.parent.mkdir(parents=True, exist_ok=True)
    temporary = copy.with_name(f"{copy.name}.tmp")
    try:
        write(source, temporary)
        os.utime(temporary, ns=(before.st_atime_ns, before.st_mtime_ns))
        temporary.replace(copy)  # quien lo lea nunca lo encuentra a medias
    finally:
        temporary.unlink(missing_ok=True)


def _without_wages(source: Path, copy: Path) -> None:
    header, rows = read_metadata(source)
    if "EfectoComprobante" not in header:
        raise ValueError("no dice cuáles son recibos de nómina.")
    kind = header.index("EfectoComprobante")
    lines = [header]
    for row in rows:
        if row[kind].strip().upper() not in NOT_PAYROLL:
            row = [value if name in PAYROLL_COLUMNS else "" for name, value in zip(header, row)]
        lines.append(row)
    copy.write_text("".join(SEPARATOR.join(line) + "\n" for line in lines), encoding="utf-8")

"""
===============================================================================
SAT Downloader Pro
Archivo    : core/stray_files.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Aparta de Recibidos lo que alguien guardó ahí por error, sin borrar nada:

    - Los emitidos por la empresa, si su original está en Emitidos.
    - Las copias de un recibido que ya está en la misma carpeta del mes.

    Antes de mover compara folio fiscal, sello, total y fecha con el original.
    Lo que no tiene original se queda y solo se avisa. Las copias que están en
    carpetas de meses distintos tampoco se tocan: así las dejó otro programa
    de descarga y puede necesitarlas.

    Los archivos quedan en Apartados\\Recibidos\\<RFC>\\<AAAA-MM>, con un Excel
    por cada vez que se movió algo.
===============================================================================
"""

from __future__ import annotations

import ctypes
import os
from collections import Counter, defaultdict
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from lxml import etree
from openpyxl import Workbook
from openpyxl.styles import Font

from reports.xml_rules import Xml

FOLDER = "Apartados"
ISSUED, COPY = "Emitido guardado en Recibidos", "Copia de un recibido"
File = tuple[str, Xml, float]
"""Mes de la carpeta, contenido y hora en que se creó (reports.xml_review.read_folder)."""

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True)


@dataclass(slots=True)
class Moved:
    reason: str
    uuid: str
    source: Path
    target: Path
    original: Path
    owner: str


@dataclass(slots=True)
class Tidied:
    files: list[File]
    """Los que se quedan en Recibidos."""
    moved: list[Moved] = field(default_factory=list)
    without_original: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        """«3 emitidos y 36 copias que guardó polizasxml en Recibidos»; vacío si no se movió nada."""

        if not self.moved:
            return ""
        count = Counter(item.reason for item in self.moved)
        parts = [f"{count[reason]:,} {one if count[reason] == 1 else many}"
                 for reason, one, many in ((ISSUED, "emitido", "emitidos"), (COPY, "copia", "copias")) if count[reason]]
        owners = sorted({item.owner for item in self.moved if item.owner})
        return " y ".join(parts) + (f" que guardó {' y '.join(owners)}" if owners else "") + " en Recibidos"

    @property
    def notes(self) -> list[str]:
        found = []
        if self.moved:
            found.append(f"Apartados: {self.summary}. Se movieron a la carpeta {FOLDER}, sin borrar nada.")
        if self.without_original:
            found.append(f"Emitidos sin original: {self.without_original:,} en Recibidos que no están en Emitidos. No se movieron.")
        if self.problems:
            found.append(f"No se pudieron apartar: {len(self.problems):,}, se intenta en la siguiente validación. {self.problems[0]}")
        return found


def tidy(base: Path, rfc: str, files: list[File]) -> Tidied:
    """Aparta lo que no va en Recibidos. files son los XML que se leyeron de ahí."""

    result = Tidied([])
    plan: list[tuple[Path, str, str, Path]] = []
    same: dict[tuple[str, str], list[File]] = defaultdict(list)
    for item in files:
        month, xml, _ = item
        if xml.problem or not xml.uuid or not xml.issued:
            continue
        if xml.issuer == rfc and xml.receiver != rfc:
            original = base / "Emitidos" / rfc / f"{xml.issued:%Y-%m}" / f"{xml.uuid.lower()}.xml"
            if original.is_file():
                plan.append((xml.path, ISSUED, xml.uuid, original))
            else:
                result.without_original += 1
        elif xml.receiver == rfc:
            same[(month, xml.uuid)].append(item)
    for (_, uuid), copies in same.items():
        if len(copies) > 1:
            # Se queda el que lleva el folio fiscal por nombre, como los guarda la app; si no hay, el más antiguo.
            copies.sort(key=lambda item: (item[1].path.stem.upper() != uuid.upper(), item[2], item[1].path.name))
            plan += [(xml.path, COPY, uuid, copies[0][1].path) for _, xml, _ in copies[1:]]

    gone = set()
    for source, reason, uuid, original in plan:
        try:
            if _facts(source) != _facts(original):
                result.problems.append(f"{source.name} no es igual a su original.")
                continue
            owner = file_owner(source)
            target = _move(source, base / FOLDER / source.relative_to(base))
        except FileNotFoundError:
            gone.add(source)  # ya lo apartó la descarga automática
            continue
        except (OSError, ValueError) as error:
            result.problems.append(f"{source.name}: {error}")
            continue
        gone.add(source)
        result.moved.append(Moved(reason, uuid, source, target, original, owner))
    result.files = [item for item in files if item[1].path not in gone]
    if result.moved:
        try:
            _write_list(result.moved, base / FOLDER, rfc)
        except OSError as error:
            result.problems.append(f"No se guardó la relación en Excel: {error}")
    return result


def _facts(path: Path) -> tuple[str, ...]:
    """Lo que identifica al comprobante. El archivo puede variar en espacios según de dónde se bajó."""

    try:
        root = etree.fromstring(path.read_bytes(), _PARSER)
    except etree.XMLSyntaxError as error:
        raise ValueError("no se pudo leer.") from error
    stamp = next(iter(root.iter("{*}TimbreFiscalDigital")), None)
    if stamp is None:
        raise ValueError("no tiene folio fiscal.")
    return stamp.get("UUID", "").upper(), *(root.get(name, "") for name in ("Sello", "Total", "Fecha"))


def _move(source: Path, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    number, wanted = 2, target
    while target.exists():
        target = wanted.with_name(f"{wanted.stem} - {number}{wanted.suffix}")
        number += 1
    os.rename(source, target)  # en Windows falla si ya existe: nunca encima otro
    return target


def _write_list(moved: list[Moved], folder: Path, rfc: str) -> None:
    book = Workbook()
    page = book.active
    page.title = FOLDER
    page.append(["Motivo", "Quién lo guardó", "Archivo", "Folio fiscal", "Dónde estaba", "Dónde quedó", "Original que se conserva"])
    for cell in page[1]:
        cell.font = Font(bold=True)
    for item in moved:
        page.append([item.reason, item.owner, item.source.name, item.uuid, str(item.source.parent), str(item.target), str(item.original)])
    for column, width in zip("ABCDEFG", (32, 20, 48, 40, 58, 110, 100)):
        page.column_dimensions[column].width = width
    page.freeze_panes = "A2"
    page.auto_filter.ref = page.dimensions
    book.save(folder / f"Relación de archivos apartados {rfc} {datetime.now():%Y%m%d %H%M%S}.xlsx")
    book.close()


def file_owner(path: Path) -> str:
    """La cuenta de Windows que guardó el archivo; vacío si no se puede saber."""

    if os.name != "nt":
        return ""
    advapi, kernel = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32")
    advapi.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, *[ctypes.POINTER(ctypes.c_void_p)] * 5]
    advapi.LookupAccountSidW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_void_p, wintypes.LPWSTR, wintypes.LPDWORD, wintypes.LPWSTR, wintypes.LPDWORD, wintypes.LPDWORD]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    owner, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    if advapi.GetNamedSecurityInfoW(str(path), 1, 1, ctypes.byref(owner), None, None, None, ctypes.byref(descriptor)):
        return ""
    try:
        name, domain = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
        sizes = wintypes.DWORD(256), wintypes.DWORD(256)
        found = advapi.LookupAccountSidW(None, owner, name, ctypes.byref(sizes[0]), domain, ctypes.byref(sizes[1]), ctypes.byref(wintypes.DWORD()))
        return name.value if found else ""
    finally:
        kernel.LocalFree(descriptor)

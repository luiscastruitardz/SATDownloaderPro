"""
===============================================================================
SAT Downloader Pro
Archivo    : reports/bank_book.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Dónde está el Excel de Bancos de cada empresa. Siempre es
    EMPRESAS\\<empresa>\\BANCOS\\BANCOS <año> <empresa>.xlsx, así que no se
    pide: trae el control de pagos y los auxiliares de IVA y retenciones.
===============================================================================
"""

from __future__ import annotations

import re
from pathlib import Path

from reports.tax_sources import plain


def folder(root: Path, company: str) -> Path | None:
    """La carpeta BANCOS de la empresa: su nombre es el inicio del nombre fiscal."""

    if not company or not root.is_dir():
        return None
    name = f"{plain(company)} "
    found = [item for item in root.iterdir() if name.startswith(f"{plain(item.name)} ") and (item / "BANCOS").is_dir()]
    return max(found, key=lambda item: len(item.name)) / "BANCOS" if found else None


def find(root: Path, company: str, year: int) -> Path | None:
    """
    El archivo del año, o el del año más cercano si ese no existe. El nombre
    debe ser exacto: así no se toman los respaldos ni las copias.
    """

    place = folder(root, company)
    if place is None:
        return None
    books = {}
    for path in place.glob("BANCOS *.xlsx"):
        match = re.fullmatch(rf"bancos (20\d\d) {re.escape(plain(place.parent.name))}", plain(path.stem))
        if match:
            books[int(match[1])] = path
    return books[min(books, key=lambda item: (abs(item - year), -item))] if books else None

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
    También lee los pagos de cada factura que registró contabilidad.
===============================================================================
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from reports.tax_sources import _day, _sheets, amount, plain

PAYMENT_SHEETS = {"aux bancos": ("bancos", "referencia", "haber"), "tarjetas cto": ("bancos", "referencia", "haber"),
                  "proveedores": ("proveedores", "folio factura", "debe")}
"""De qué columnas sale el pago en cada auxiliar."""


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

    found = books(root, company)
    return found[min(found, key=lambda item: (abs(item - year), -item))] if found else None


def books(root: Path, company: str) -> dict[int, Path]:
    """Los archivos de la empresa por año."""

    place = folder(root, company)
    if place is None:
        return {}
    found = {}
    for path in place.glob("BANCOS *.xlsx"):
        match = re.fullmatch(rf"bancos (20\d\d) {re.escape(plain(place.parent.name))}", plain(path.stem))
        if match:
            found[int(match[1])] = path
    return found


def read_payments(path: Path | str) -> dict[str, list[list[tuple[date, Decimal]]]]:
    """
    Pagos registrados en contabilidad por folio de factura: los de bancos y
    tarjetas, y aparte los de proveedores, porque son los mismos pagos. El
    control de pagos solo trae la fecha del primero.
    """

    found: dict[str, dict[str, list[tuple[date, Decimal]]]] = {}
    for name, rows in _sheets(path, tuple(PAYMENT_SHEETS)):
        if plain(name) not in PAYMENT_SHEETS:
            continue
        source, *columns = PAYMENT_SHEETS[plain(name)]
        header = next((index for index, row in enumerate(rows[:15]) if {"fecha", *columns} <= {plain(cell) for cell in row}), None)
        if header is None:
            continue
        labels = [plain(cell) for cell in rows[header]]
        when, folio, paid = (labels.index(label) for label in ("fecha", *columns))
        for row in rows[header + 1:]:
            value, day = row[folio], _day(row[when])
            key = str(int(value) if isinstance(value, float) and value.is_integer() else value).strip().upper()
            money = amount(row[paid])
            if key and day and money:
                found.setdefault(key, {}).setdefault(source, []).append((day, money))
    return {key: list(sources.values()) for key, sources in found.items()}

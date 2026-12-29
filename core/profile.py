"""
===============================================================================
SAT Downloader Pro
Archivo    : core/profile.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Perfil del equipo. Sin archivo perfil.json la app es completa (equipo de
    Luis). Con perfil.json junto al programa (lo deja el instalador para
    quienes hacen pólizas) la app queda restringida:

        {"perfil": "polizas",
         "carpeta": "\\\\GERENCIACIGSA",
         "empresas": [{"rfc": "CIG170717P5A", "nombre": "COMEDORES ..."}]}

    - Panel, Descarga masiva (XML recibidos), XML Descargados, Reportes, DIOT,
      IVA e Impuestos. Sin los sueldos del personal: ni el reporte de
      nóminas ni los recibos en XML Descargados.
    - Consulta el Excel de Bancos, la DIOT aplicada, las declaraciones y lo
      autorizado por el administrador, sin modificarlos (core/consultation.py).
    - La carpeta de descargas es la indicada (la compartida en la red).
    - Las empresas se dan de alta sin e.firma; solo se guarda su CIEC.
===============================================================================
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from shared.paths import Paths

PROFILE_FILE = "perfil.json"
RESTRICTED = "polizas"


@dataclass(frozen=True, slots=True)
class Profile:
    name: str = "completo"
    folder: str = ""
    companies: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    @property
    def restricted(self) -> bool:
        return self.name == RESTRICTED

    @classmethod
    def load(cls, path: Path | None = None) -> "Profile":
        path = path or profile_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return cls()
        companies = tuple(
            (str(item.get("rfc", "")).strip().upper(), str(item.get("nombre", "")).strip())
            for item in data.get("empresas", [])
            if str(item.get("rfc", "")).strip()
        )
        return cls(
            name=str(data.get("perfil", "completo")).strip().lower(),
            folder=str(data.get("carpeta", "")).strip(),
            companies=companies,
        )


def profile_path() -> Path:
    """perfil.json junto al .exe (instalado) o en la carpeta del proyecto."""

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / PROFILE_FILE
    return Paths.ROOT / PROFILE_FILE

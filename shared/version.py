"""
===============================================================================
SAT Downloader Pro
Archivo    : shared/version.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Nombre y versión de la app: se cambian aquí; el menú, la ventana y
    «Configuración» los toman de este archivo.

    La app se llamaba «SAT Downloader Pro». Las carpetas, la tarea de Windows
    y la protección de las e.firmas siguen con «SATDownloaderPro»: si se
    cambian, la app deja de encontrar lo guardado.
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Version:
    """Información oficial del producto."""

    name: str = "Descarga XML SAT"
    version: str = "1.1.0"
    build: str = "2026.12.29"
    company: str = "CIGSA"
    author: str = "Luis Castruita"
    copyright: str = "© 2026 CIGSA"


APP = Version()
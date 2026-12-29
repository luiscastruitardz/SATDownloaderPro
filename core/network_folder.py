"""
===============================================================================
SAT Downloader Pro
Archivo    : core/network_folder.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Acceso a la carpeta compartida desde los equipos de pólizas.

    Con una contraseña de red equivocada, cada carpeta que se lee cuenta como
    un intento fallido y Windows bloquea la cuenta (10 intentos). Por eso se
    revisa una sola vez y, si falla, no se toca la red hasta reintentar.
===============================================================================
"""

from __future__ import annotations

import os
from pathlib import Path

CREDENTIAL = (
    "Revise la credencial de Windows guardada en esta computadora (Panel de control › "
    "Administrador de credenciales)."
)
REASONS = {
    5: "la cuenta con la que entra esta computadora no tiene permiso. Pida acceso al administrador.",
    86: f"la contraseña de red no es correcta. {CREDENTIAL}",
    1219: "Windows ya tiene abierta una conexión con otro usuario. Cierre la sesión de Windows y vuelva a entrar.",
    1326: f"el usuario o la contraseña de red no son correctos. {CREDENTIAL}",
    1330: "la contraseña de la cuenta de red ya venció. Avise al administrador.",
    1331: "la cuenta de red está deshabilitada. Avise al administrador.",
    1907: "la contraseña de la cuenta de red ya venció. Avise al administrador.",
    1909: (
        "la cuenta de red está bloqueada por intentos con contraseña equivocada. "
        f"{CREDENTIAL} Espere 10 minutos y presione «Reintentar»."
    ),
}
UNREACHABLE = {51, 53, 59, 64, 67, 121, 1203, 1231, 1232}


def describe(error: OSError, folder: Path | str) -> str:
    """Explicación para el usuario de por qué no se puede usar la carpeta."""

    name = str(folder).rstrip("\\")
    code = getattr(error, "winerror", None)
    if code in REASONS:
        reason = REASONS[code]
    elif code in UNREACHABLE:
        reason = "no se encontró la computadora o la carpeta compartida. Revise que esté encendida y en la misma red."
    else:
        reason = f"{error.strerror or error}."
    return f"No se puede entrar a {name}: {reason}"


def access_problem(folder: Path | str) -> str:
    """Vacío si se puede leer la carpeta; si no, el motivo. Hace un solo intento."""

    try:
        with os.scandir(folder):
            return ""
    except OSError as error:
        return describe(error, folder)


def why_not_ready(ctx) -> str:
    """
    Por qué no se puede leer todavía la carpeta de red; vacío si se puede.
    Las pantallas lo revisan antes de leer: cada intento fallido puede
    bloquear la cuenta de red.
    """

    problem = getattr(ctx, "folder_problem", "")
    return "Revisando el acceso a la carpeta de red…" if problem is None else problem

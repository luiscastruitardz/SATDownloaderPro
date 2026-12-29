"""
===============================================================================
SAT Downloader Pro
Archivo    : packaging/instalador.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Instalador para los equipos de pólizas («Instalar Descarga XML SAT.exe»).
    Lo arma scripts/crear_instalador.py; lleva dentro la app (app.zip) y el
    perfil del equipo (perfil.json).

    Instala para el usuario de Windows que lo ejecuta, sin permisos de
    administrador, en %LOCALAPPDATA%\\Programs\\SATDownloaderPro, con accesos
    directos en el escritorio y en el menú Inicio. Volver a ejecutarlo
    actualiza la app; los datos del usuario (CIEC guardada, registro) viven
    aparte, en %LOCALAPPDATA%\\SATDownloaderPro, y se conservan.
===============================================================================
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

TITLE = "Descarga XML SAT"
OLD_TITLE = "SAT Downloader Pro"
"""Nombre anterior: al actualizar se quita su acceso directo."""
EXE = "SATDownloaderPro.exe"
YES_NO, QUESTION, INFO, ERROR, YES = 0x4, 0x20, 0x40, 0x10, 6
NO_WINDOW = 0x08000000


def box(text: str, flags: int) -> int:
    return ctypes.windll.user32.MessageBoxW(0, text, TITLE, flags)


def running() -> bool:
    output = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {EXE}", "/NH"],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    ).stdout
    return EXE.lower() in output.lower()


def shortcut(folder_kind: str, target: Path) -> None:
    """Acceso directo en el escritorio o en Programas del menú Inicio."""

    def quoted(value) -> str:
        return "'" + str(value).replace("'", "''") + "'"  # comillas de PowerShell

    exe, work = quoted(target / EXE), quoted(target)
    script = (
        f"$folder = [Environment]::GetFolderPath('{folder_kind}');"
        "$shell = New-Object -ComObject WScript.Shell;"
        f"$link = $shell.CreateShortcut((Join-Path $folder '{TITLE}.lnk'));"
        f"$link.TargetPath = {exe};"
        f"$link.WorkingDirectory = {work};"
        f"$link.IconLocation = {quoted(str(target / EXE) + ',0')};"
        "$link.Save();"
        f"$old = Join-Path $folder '{OLD_TITLE}.lnk';"
        "if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old }"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        check=True, creationflags=NO_WINDOW,
    )


def main() -> int:
    payload = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    programs = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Programs"
    target = programs / "SATDownloaderPro"

    answer = box(
        f"Se instalará {TITLE} para el equipo de pólizas, para este usuario de Windows, en:\n\n"
        f"{target}\n\nSi ya estaba instalada, se actualiza y se conserva la CIEC guardada.\n\n¿Continuar?",
        YES_NO | QUESTION,
    )
    if answer != YES:
        return 0
    if running():
        box(f"{TITLE} está abierta. Ciérrela con el botón «Salir» y vuelva a ejecutar el instalador.", ERROR)
        return 1

    staging = programs / "SATDownloaderPro.nuevo"
    try:
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        with zipfile.ZipFile(payload / "app.zip") as archive:
            archive.extractall(staging)
        shutil.copy2(payload / "perfil.json", staging / "perfil.json")
        if target.exists():
            shutil.rmtree(target)
        staging.rename(target)
        shortcut("Desktop", target)
        shortcut("Programs", target)
    except (OSError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        shutil.rmtree(staging, ignore_errors=True)
        box(f"No se pudo instalar:\n\n{error}", ERROR)
        return 1

    box(
        f"Listo. {TITLE} quedó instalada, con su acceso directo en el escritorio.\n\n"
        "La primera vez, quien administra debe capturar la contraseña CIEC de cada empresa "
        "en «Descarga masiva».",
        INFO,
    )
    subprocess.Popen([str(target / EXE)], cwd=str(target), creationflags=NO_WINDOW)
    return 0


if __name__ == "__main__":
    sys.exit(main())

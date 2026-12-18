"""
===============================================================================
SAT Downloader Pro
Archivo    : scripts/crear_instalador.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Arma «dist\\Instalar SATDownloaderPro.exe» para los equipos de pólizas.

    Uso:  python scripts/crear_instalador.py [--carpeta \\\\GERENCIACIGSA]

    1. Empaqueta la app con PyInstaller (no necesita Python en el otro equipo).
    2. Escribe perfil.json: perfil de pólizas, carpeta de red y las empresas
       guardadas en este equipo (solo RFC y nombre; nunca e.firma ni CIEC).
    3. Junta todo en un instalador de un solo archivo.

    Requiere: python -m pip install pyinstaller
===============================================================================
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BUILD = ROOT / "build"
DIST = ROOT / "dist"
INSTALLER_NAME = "Instalar SATDownloaderPro"


def make_icon(path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ui import theme

    app = QApplication.instance() or QApplication([])
    pixmap = theme.app_icon().pixmap(256, 256)
    if not pixmap.save(str(path), "ICO"):
        raise SystemExit("No se pudo crear el ícono.")
    del app


def pyinstaller(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", *args], check=True, cwd=ROOT)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--carpeta", default=r"\\GERENCIACIGSA",
                        help="Carpeta de red con Recibidos\\RFC\\AAAA-MM (por omisión \\\\GERENCIACIGSA)")
    args = parser.parse_args()

    from core.workspace import Workspace

    companies = [{"rfc": item.rfc, "nombre": item.name} for item in Workspace.default().credentials().list()]
    if not companies:
        raise SystemExit("No hay empresas guardadas en este equipo.")

    shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir(parents=True)
    icon = BUILD / "app.ico"
    make_icon(icon)

    print("1/3 Empaquetando la app…")
    pyinstaller(
        "--windowed", "--name", "SATDownloaderPro", "--icon", str(icon),
        "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
        "--exclude-module", "tkinter", str(ROOT / "app.py"),
    )

    print("2/3 Perfil y paquete…")
    profile = {"perfil": "polizas", "carpeta": args.carpeta, "empresas": companies}
    (BUILD / "perfil.json").write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    app_folder = BUILD / "dist" / "SATDownloaderPro"
    with zipfile.ZipFile(BUILD / "app.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in app_folder.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(app_folder))

    print("3/3 Instalador…")
    pyinstaller(
        "--onefile", "--windowed", "--name", INSTALLER_NAME, "--icon", str(icon),
        "--add-data", f"{BUILD / 'app.zip'}{os.pathsep}.", "--add-data", f"{BUILD / 'perfil.json'}{os.pathsep}.",
        "--distpath", str(DIST), "--workpath", str(BUILD / "work-instalador"), "--specpath", str(BUILD),
        str(ROOT / "packaging" / "instalador.py"),
    )
    output = DIST / f"{INSTALLER_NAME}.exe"
    print(f"\nListo: {output} ({output.stat().st_size / 1_048_576:.0f} MB)")
    print(f"Carpeta de red: {args.carpeta}")
    print("Empresas: " + ", ".join(f"{c['rfc']} {c['nombre']}" for c in companies))
    return 0


if __name__ == "__main__":
    sys.exit(main())

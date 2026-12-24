"""
Las pruebas nunca usan data/SATDownloader.db: es la base de la app. Cada
proceso de pruebas tiene la suya, así también pueden correr al mismo tiempo.
"""

import tempfile
from pathlib import Path

from shared.paths import Paths

_folder = tempfile.TemporaryDirectory(prefix="satdownloader_pruebas_", ignore_cleanup_errors=True)
Paths.DATABASE_FILE = Path(_folder.name) / "pruebas.db"

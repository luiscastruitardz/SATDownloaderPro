"""
===============================================================================
SAT Downloader Pro
Archivo    : app.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Abre la aplicación de escritorio.
    Uso:  pythonw app.py     (sin ventana de consola)
===============================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from core.workspace import Workspace
    from shared.constants import Constants
    from ui import theme
    from ui.context import AppContext
    from ui.main_window import MainWindow

    if sys.platform == "win32":
        import ctypes

        # Para que Windows muestre el ícono de la app en la barra de tareas.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SATDownloaderPro.App")

    app = QApplication(sys.argv)
    app.setApplicationName(Constants.APP_NAME)
    app.setStyle("Fusion")
    app.setFont(theme.ui_font(10))
    app.setStyleSheet(theme.STYLESHEET)
    app.setWindowIcon(theme.app_icon())

    ctx = AppContext(Workspace.default())
    window = MainWindow(ctx)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/settings.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Configuración: carpeta de XML y dónde guarda la app sus datos.
===============================================================================
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from shared.constants import Constants
from ui.widgets import Card, PageHeader


class SettingsPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)
        layout.addWidget(PageHeader("Configuración", "Dónde se guardan los XML y los datos de la app."))

        folder = Card(
            "Carpeta de XML",
            "Los XML se acomodan así: Recibidos o Emitidos \\ RFC \\ AAAA-MM \\ uuid.xml, y la Metadata en "
            "RecibidosMetadata o EmitidosMetadata. Nunca se sobrescribe un archivo que ya exista.",
        )
        self.folder = QLabel()
        self.folder.setStyleSheet("font-weight: 600; font-size: 11pt;")
        self.folder.setWordWrap(True)
        folder.body.addWidget(self.folder)
        change = QPushButton("Cambiar carpeta")
        change.clicked.connect(self._change)
        open_button = QPushButton("Abrir")
        open_button.clicked.connect(lambda: self._open(self.ctx.workspace.cfdi_folder))
        folder.head.addWidget(open_button)
        folder.head.addWidget(change)
        layout.addWidget(folder)

        data = Card("Datos de la app")
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(10)
        data.body.addLayout(self.grid)
        layout.addWidget(data)

        about = Card(f"{Constants.APP_NAME} {Constants.APP_VERSION}")
        text = QLabel(
            "Descarga masiva de CFDI con el servicio web del SAT (versión 1.5). "
            "El SAT acepta 2 veces la misma solicitud de por vida; la app lleva la cuenta y avisa antes."
        )
        text.setObjectName("muted")
        text.setWordWrap(True)
        about.body.addWidget(text)
        layout.addWidget(about)
        layout.addStretch()

    def refresh(self) -> None:
        workspace = self.ctx.workspace
        self.folder.setText(str(workspace.cfdi_folder))

        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        rows = (
            ("Paquetes ZIP del SAT", workspace.packages_dir),
            ("Registro de descargas", workspace.database_file),
            ("Bitácora de la descarga automática", workspace.log_file),
        )
        for row, (caption, path) in enumerate(rows):
            label = QLabel(caption)
            label.setObjectName("muted")
            value = QLabel(str(path))
            value.setWordWrap(True)
            button = QPushButton("Abrir")
            button.clicked.connect(lambda _=False, p=path: self._open(p))
            self.grid.addWidget(label, row, 0)
            self.grid.addWidget(value, row, 1)
            self.grid.addWidget(button, row, 2)
        self.grid.setColumnStretch(1, 1)

    def _change(self) -> None:
        current = str(self.ctx.workspace.cfdi_folder)
        chosen = QFileDialog.getExistingDirectory(self, "Carpeta de XML", current)
        if not chosen or Path(chosen) == Path(current):
            return
        answer = QMessageBox.question(
            self,
            "Cambiar carpeta",
            f"Las descargas nuevas se guardarán en:\n{chosen}\n\n"
            "Los XML que ya están en la carpeta anterior no se mueven. ¿Continuar?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.ctx.workspace.set_cfdi_folder(Path(chosen))
            self.window.toast.show_message("Carpeta cambiada.", "ok")
            self.refresh()

    @staticmethod
    def _open(path: Path) -> None:
        target = path if path.is_dir() else path.parent
        if target.exists():
            os.startfile(str(target))  # noqa: S606

"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/companies.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Empresas y e.firma: las e.firmas guardadas con su vigencia, agregar una
    nueva y quitarla. La contraseña se guarda protegida con el usuario de
    Windows y nunca se muestra.
===============================================================================
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui import logic, theme
from ui.widgets import Card, IconLabel, PageHeader, run_in_background

# La vigencia de una e.firma es de 4 años.
FIEL_DAYS = 4 * 365


class FileField(QWidget):
    def __init__(self, caption: str, pattern: str, parent=None) -> None:
        super().__init__(parent)
        self.caption = caption
        self.pattern = pattern
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Elija el archivo…")
        self.edit.setMinimumWidth(360)
        button = QPushButton("Buscar")
        button.clicked.connect(self._browse)
        layout.addWidget(self.edit, 1)
        layout.addWidget(button)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.caption, self.edit.text(), self.pattern)
        if path:
            self.edit.setText(path)

    def path(self) -> Path:
        return Path(self.edit.text().strip().strip('"'))


class AddFielDialog(QDialog):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.saved = None
        self.setWindowTitle("Agregar e.firma")
        self.setMinimumWidth(620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)
        title = QLabel("Agregar e.firma")
        title.setObjectName("cardTitle")
        layout.addWidget(title)
        hint = QLabel(
            "La contraseña se guarda cifrada con su usuario de Windows: solo esta cuenta en "
            "esta computadora puede usarla, y la descarga automática no se la vuelve a pedir."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.cer = FileField("Certificado (.cer)", "Certificado (*.cer)")
        self.key = FileField("Llave privada (.key)", "Llave privada (*.key)")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("Contraseña de la llave privada")
        form.addRow("Certificado .cer", self.cer)
        form.addRow("Llave .key", self.key)
        form.addRow("Contraseña", self.password)
        layout.addLayout(form)

        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {theme.RED};")
        self.error.hide()
        layout.addWidget(self.error)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText("Validar y guardar")
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("primary")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _save(self) -> None:
        cer, key, password = self.cer.path(), self.key.path(), self.password.text()
        if not cer.is_file() or not key.is_file() or not password:
            self._show_error("Elija el .cer, el .key y escriba la contraseña.")
            return

        store = self.ctx.workspace.credentials()
        self.buttons.setEnabled(False)
        self.error.hide()
        self.progress.show()

        def done(saved) -> None:
            self.saved = saved
            self.accept()

        def failed(message: str) -> None:
            self.progress.hide()
            self.buttons.setEnabled(True)
            self._show_error(message)

        run_in_background(lambda: store.save(cer, key, password), done, failed)
        self.password.clear()

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()


class FielCard(Card):
    def __init__(self, item, current: bool, on_select, on_remove) -> None:
        super().__init__(padding=18)
        today = date.today()
        valid = date.fromisoformat(item.valid_until) if item.valid_until else None
        days = (valid - today).days if valid else None

        top = QHBoxLayout()
        top.addWidget(IconLabel("key", 18, theme.PRIMARY))
        texts = QVBoxLayout()
        texts.setSpacing(0)
        name = QLabel(item.name)
        name.setStyleSheet("font-weight: 600; font-size: 11.5pt;")
        name.setWordWrap(True)
        rfc = QLabel(item.rfc)
        rfc.setObjectName("muted")
        texts.addWidget(name)
        texts.addWidget(rfc)
        top.addLayout(texts, 1)
        if current:
            badge = QLabel("En uso")
            badge.setStyleSheet(
                f"background: {theme.PRIMARY_SOFT}; color: {theme.PRIMARY}; border-radius: 10px;"
                "padding: 3px 10px; font-weight: 600; font-size: 8.5pt;"
            )
            top.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)

        if days is not None:
            color = theme.RED if days <= 30 else theme.AMBER if days <= 90 else theme.GREEN
            bar = QProgressBar()
            bar.setRange(0, FIEL_DAYS)
            bar.setValue(max(0, min(days, FIEL_DAYS)))
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            bar.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; border-radius: 4px; }}")
            self.body.addWidget(bar)
            text = (
                f"Vencida desde el {logic.fmt_date(valid)}" if days < 0
                else f"Vigente hasta el {logic.fmt_date(valid)} · quedan {days:,} días"
            )
            note = QLabel(text)
            note.setStyleSheet(f"color: {color if days <= 90 else theme.MUTED};")
            self.body.addWidget(note)

        buttons = QHBoxLayout()
        buttons.addStretch()
        if not current:
            use = QPushButton("Usar esta empresa")
            use.clicked.connect(lambda: on_select(item.rfc))
            buttons.addWidget(use)
        remove = QPushButton("Quitar")
        remove.setObjectName("danger")
        remove.clicked.connect(lambda: on_remove(item))
        buttons.addWidget(remove)
        self.body.addLayout(buttons)


class CompaniesPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)
        header = PageHeader(
            "Empresas y e.firma",
            "Cada empresa descarga con su propia e.firma. Elija en la barra lateral con cuál trabajar.",
        )
        add = QPushButton("  Agregar e.firma")
        add.setObjectName("primary")
        add.clicked.connect(self._add)
        header.actions.addWidget(add)
        layout.addWidget(header)

        self.cards = QVBoxLayout()
        self.cards.setSpacing(14)
        layout.addLayout(self.cards)
        layout.addStretch()

    def refresh(self) -> None:
        while self.cards.count():
            item = self.cards.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        saved = self.ctx.companies()
        if not saved:
            empty = Card(
                "Todavía no hay e.firmas",
                "Agregue la e.firma (.cer, .key y contraseña) de la empresa para poder descargar del SAT.",
            )
            self.cards.addWidget(empty)
            return

        for item in saved:
            self.cards.addWidget(
                FielCard(item, item.rfc == self.ctx.rfc, self.ctx.set_company, self._remove)
            )

    def _add(self) -> None:
        dialog = AddFielDialog(self.ctx, self)
        if dialog.exec() and dialog.saved:
            self.window.toast.show_message(
                f"e.firma guardada: {dialog.saved.name} ({dialog.saved.rfc}).", "ok"
            )
            self.ctx.companies_updated()
            if not self.ctx.rfc or self.ctx.rfc != dialog.saved.rfc and len(self.ctx.companies()) == 1:
                self.ctx.set_company(dialog.saved.rfc)
            self.refresh()

    def _remove(self, item) -> None:
        schedule = self.ctx.workspace.schedule_settings()
        extra = (
            "\n\nOjo: la descarga automática usa esta e.firma y dejará de funcionar."
            if schedule and item.rfc in schedule.rfcs else ""
        )
        answer = QMessageBox.question(
            self,
            "Quitar e.firma",
            f"Se quitará la e.firma guardada de {item.name} ({item.rfc}). Sus archivos .cer y .key "
            f"y los XML descargados no se tocan.{extra}\n\n¿Quitarla?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.ctx.workspace.credentials().remove(item.rfc)
            self.ctx.companies_updated()
            self.refresh()

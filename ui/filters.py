"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/filters.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Filtros opcionales de una descarga: RFC de la contraparte y tipo de
    comprobante. Lo predeterminado es «Todos» (sin filtro).
===============================================================================
"""

from __future__ import annotations

from PySide6.QtCore import QRegularExpression, Signal
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QWidget

from models.enums import DocumentType
from sat.request_manager import is_valid_rfc, normalize_rfc

TYPES = {
    "Todos": None,
    "Ingreso": DocumentType.INGRESO,
    "Egreso": DocumentType.EGRESO,
    "Nómina": DocumentType.NOMINA,
    "Pago": DocumentType.PAGO,
}

class FilterRow(QWidget):
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        label = QLabel("RFC")
        label.setObjectName("muted")
        layout.addWidget(label)
        self.rfc_edit = QLineEdit()
        self.rfc_edit.setPlaceholderText("Todos")
        self.rfc_edit.setFixedWidth(160)
        self.rfc_edit.setMaxLength(13)
        self.rfc_edit.setValidator(
            QRegularExpressionValidator(QRegularExpression("[A-Za-zÑñ&0-9]{0,13}"), self)
        )
        self.rfc_edit.setToolTip(
            "Opcional. En recibidos es el RFC de quien emitió; en emitidos, el del cliente."
        )
        self.rfc_edit.textEdited.connect(self._upper)
        layout.addWidget(self.rfc_edit)

        layout.addSpacing(12)
        label = QLabel("Tipo")
        label.setObjectName("muted")
        layout.addWidget(label)
        self.type_box = QComboBox()
        self.type_box.addItems(TYPES)
        self.type_box.setMinimumWidth(130)
        self.type_box.currentIndexChanged.connect(lambda _: self.changed.emit())
        layout.addWidget(self.type_box)
        layout.addStretch()

    def _upper(self, text: str) -> None:
        position = self.rfc_edit.cursorPosition()
        self.rfc_edit.setText(text.upper())
        self.rfc_edit.setCursorPosition(position)
        self.changed.emit()

    def rfc(self) -> str:
        return normalize_rfc(self.rfc_edit.text())

    def document_type(self) -> DocumentType | None:
        return TYPES[self.type_box.currentText()]

    def problem(self) -> str:
        """Texto del problema, o vacío si los filtros son válidos."""

        if self.rfc() and not is_valid_rfc(self.rfc()):
            return f"El RFC {self.rfc()} no es válido (12 o 13 caracteres)."
        return ""

    def describe(self) -> str:
        parts = []
        if self.document_type():
            parts.append(f"solo tipo {self.type_box.currentText()}")
        if self.rfc():
            parts.append(f"solo RFC {self.rfc()}")
        return ", ".join(parts)

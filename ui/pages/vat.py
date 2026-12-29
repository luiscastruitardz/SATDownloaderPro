"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/vat.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Sección «IVA» del menú, separada de la DIOT: el previo a una fecha y la
    validación de lo declarado.
===============================================================================
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from ui.pages.diot import DiotPage
from ui.pages.vat_check import VatCheckPanel
from ui.pages.vat_preview import VatPreviewPanel
from ui.widgets import Card, PageHeader


class VatPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(18)
        layout.addWidget(PageHeader(
            "IVA",
            "Previo: cuánto se pagaría a una fecha. Validar: lo declarado, o lo que se va a declarar, contra contabilidad, XML y DIOT.",
        ))
        self.preview, self.check = VatPreviewPanel(ctx), VatCheckPanel(ctx, blocked=self._diot_pending)
        self.stack, self.options = QStackedWidget(), QButtonGroup(self)
        row = QHBoxLayout()
        row.setSpacing(8)
        for index, (name, hint, panel) in enumerate((
            ("Previo de IVA", "Cuánto IVA se pagaría a una fecha, con lo que ya está en el banco aunque no tenga póliza.", self.preview),
            ("Validar IVA", "IVA trasladado, acreditable y retenciones: lo declarado contra contabilidad, XML y DIOT.", self.check),
        )):
            chip = QPushButton(name)
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(hint)
            self.options.addButton(chip, index)
            row.addWidget(chip)
            self.stack.addWidget(panel)
        row.addStretch()
        layout.addLayout(row)
        self.options.button(0).setChecked(True)
        self.options.idClicked.connect(self.stack.setCurrentIndex)
        card = Card(padding=16)
        card.body.addWidget(self.stack, 1)
        layout.addWidget(card, 1)

    def refresh(self) -> None:
        self.preview.refresh()
        self.check.refresh()

    def _diot_pending(self, month: str) -> str:
        """Validar usa lo aplicado en la DIOT: avisa si ese mes tiene cambios sin aplicar."""

        for page in getattr(self.window, "pages", ()):
            if isinstance(page, DiotPage) and page.has_unsaved(month):
                return "La DIOT de ese mes tiene cambios sin aplicar: presione «Aplicar» en DIOT y después «Validar»."
        return ""

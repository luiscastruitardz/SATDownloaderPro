"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/main_window.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Ventana principal: barra lateral con empresa y secciones, y el área
    de contenido.
===============================================================================
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from shared.constants import Constants
from ui import theme
from ui.context import AppContext
from ui.pages.companies import CompaniesPage
from ui.pages.dashboard import DashboardPage
from ui.pages.diot import DiotPage
from ui.pages.downloads import DownloadsPage
from ui.pages.portal import PortalPage
from ui.pages.reports import ReportsPage
from ui.pages.schedule import SchedulePage
from ui.pages.settings import SettingsPage
from ui.pages.taxes import TaxesPage
from ui.pages.vat import VatPage
from ui.pages.xml_files import XmlFilesPage
from ui.widgets import Toast

SECTIONS = (
    ("home", "Panel", DashboardPage),
    ("download", "Descarga masiva", PortalPage),
    ("cloud", "WebService", DownloadsPage),
    ("xml", "XML Descargados", XmlFilesPage),
    ("report", "Reportes", ReportsPage),
    ("diot", "DIOT", DiotPage),
    ("vat", "IVA", VatPage),
    ("taxes", "Impuestos", TaxesPage),
    ("clock", "Descarga automática", SchedulePage),
    ("company", "Empresas y e.firma", CompaniesPage),
    ("settings", "Configuración", SettingsPage),
)


# Equipos de pólizas (perfil restringido): sin e.firma, WebService ni configuración.
RESTRICTED_PAGES = (DashboardPage, PortalPage, XmlFilesPage, ReportsPage, DiotPage, VatPage, TaxesPage)


def sections_for(profile) -> tuple:
    if profile.restricted:
        return tuple(section for section in SECTIONS if section[2] in RESTRICTED_PAGES)
    return SECTIONS


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.sections = sections_for(ctx.profile)
        self.setWindowTitle(Constants.APP_NAME)
        self.setWindowIcon(theme.app_icon())
        self.resize(1360, 860)
        self.setMinimumSize(1100, 700)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(root)

        layout.addWidget(self._sidebar())

        content = QWidget()
        content.setObjectName("content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        content_layout.addWidget(self.stack)
        layout.addWidget(content, 1)

        self.toast = Toast(self)
        self.pages = []
        for _, _, page_class in self.sections:
            page = page_class(ctx, self)
            page.setObjectName("page")
            page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.stack.addWidget(scroll)
            self.pages.append(page)

        ctx.notice.connect(self.toast.show_message)
        ctx.status.connect(self._set_status)
        ctx.working.connect(self._set_working)
        ctx.company_changed.connect(self._company_changed)
        ctx.data_changed.connect(self._refresh_visible)
        ctx.folder_checked.connect(self._refresh_visible)

        self._fill_companies()
        self.go(0)

    # -- barra lateral ----------------------------------------------------

    def _sidebar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("sidebar")
        bar.setFixedWidth(258)
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(16, 22, 16, 16)
        layout.setSpacing(4)  # con 11 secciones el menú cabe completo en la ventana más chica

        brand = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(theme.app_icon().pixmap(40, 40))
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        name = QLabel(Constants.APP_NAME)
        name.setObjectName("brandName")
        tag = QLabel("Equipo de pólizas" if self.ctx.profile.restricted else "Descarga masiva de CFDI")
        tag.setObjectName("brandTag")
        names.addWidget(name)
        names.addWidget(tag)
        brand.addLayout(names, 1)
        layout.addLayout(brand)
        layout.addSpacing(22)

        label = QLabel("EMPRESA")
        label.setObjectName("sidebarLabel")
        layout.addWidget(label)
        self.company_box = QComboBox()
        self.company_box.setObjectName("companyBox")
        self.company_box.currentIndexChanged.connect(self._company_selected)
        layout.addWidget(self.company_box)
        self.company_name = QLabel("")
        self.company_name.setObjectName("brandTag")
        self.company_name.setWordWrap(True)
        layout.addWidget(self.company_name)
        layout.addSpacing(14)

        label = QLabel("MENÚ")
        label.setObjectName("sidebarLabel")
        layout.addWidget(label)

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        for index, (icon, text, _) in enumerate(self.sections):
            button = QPushButton(f"  {text}")
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if theme.glyph(icon):
                button.setText(f"{theme.glyph(icon)}    {text}")
                button.setStyleSheet(
                    f"font-family: '{theme.icon_family()}', 'Segoe UI Variable Text', 'Segoe UI';"
                )
            self.nav.addButton(button, index)
            layout.addWidget(button)
        self.nav.idClicked.connect(self.go)

        layout.addStretch()

        exit_button = QPushButton("  Salir")
        exit_button.setObjectName("navButton")
        exit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        exit_button.setToolTip("Cerrar la aplicación (Ctrl+Q)")
        if theme.glyph("power"):
            exit_button.setText(f"{theme.glyph('power')}    Salir")
            exit_button.setStyleSheet(
                f"font-family: '{theme.icon_family()}', 'Segoe UI Variable Text', 'Segoe UI';"
            )
        exit_button.clicked.connect(self.close)
        layout.addWidget(exit_button)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)
        layout.addSpacing(10)

        status_row = QHBoxLayout()
        self.status_dot = QLabel("●")
        self.status_dot.setObjectName("statusDot")
        status_row.addWidget(self.status_dot)
        self.status_label = QLabel("Listo")
        self.status_label.setObjectName("sidebarFoot")
        self.status_label.setWordWrap(True)
        status_row.addWidget(self.status_label, 1)
        layout.addLayout(status_row)

        version = QLabel(f"Versión {Constants.APP_VERSION}")
        version.setObjectName("sidebarFoot")
        layout.addWidget(version)
        return bar

    def _fill_companies(self) -> None:
        self.company_box.blockSignals(True)
        self.company_box.clear()
        for item in self.ctx.companies():
            self.company_box.addItem(item.rfc, item.rfc)
            self.company_box.setItemData(
                self.company_box.count() - 1, item.name, Qt.ItemDataRole.ToolTipRole
            )
        if self.company_box.count() == 0:
            self.company_box.addItem("Sin e.firma guardada", "")
        self.company_box.setCurrentIndex(max(self.company_box.findData(self.ctx.rfc), 0))
        names = {item.rfc: item.name for item in self.ctx.companies()}
        self.company_name.setText(names.get(self.ctx.rfc, ""))
        self.company_box.blockSignals(False)

    def _company_selected(self, index: int) -> None:
        rfc = self.company_box.itemData(index) or ""
        self.ctx.set_company(rfc)

    def _company_changed(self, rfc: str) -> None:
        self._fill_companies()
        for page in self.pages:
            page.refresh()

    # -- navegación -------------------------------------------------------

    def go(self, index: int) -> None:
        self.nav.button(index).setChecked(True)
        self.stack.setCurrentIndex(index)
        self.pages[index].refresh()

    def go_to(self, page_class) -> None:
        for index, (_, _, cls) in enumerate(self.sections):
            if cls is page_class:
                self.go(index)

    def _refresh_visible(self) -> None:
        self.pages[self.stack.currentIndex()].refresh()

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _set_working(self, working: bool) -> None:
        self._working = working
        self.status_dot.setStyleSheet(f"color: {theme.AMBER if working else theme.ACCENT};")
        if working:
            self.status_label.setText("Trabajando con el SAT…")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.toast.isVisible():
            self.toast.move(
                self.width() - self.toast.width() - 28,
                self.height() - self.toast.height() - 28,
            )

    def closeEvent(self, event) -> None:
        if getattr(self, "_working", False):
            answer = QMessageBox.question(
                self,
                "Salir",
                "La app está trabajando con el SAT. Si sale, termina el paso en curso y "
                "lo pendiente queda registrado para retomarse después.\n\n¿Salir?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.ctx.shutdown()
        super().closeEvent(event)


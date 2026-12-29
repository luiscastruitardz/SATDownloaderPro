"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/theme.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Colores, tipografía, íconos (fuente de íconos de Windows) y hoja de
    estilo de la aplicación.
===============================================================================
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget

from models.enums import SatRequestState

# ----------------------------------------------------------------------
# Colores
# ----------------------------------------------------------------------

INK = "#0B1B2B"          # barra lateral
INK_2 = "#13283D"
INK_ACTIVE = "#1B3A57"
SIDEBAR_TEXT = "#9FB1C5"

BG = "#F2F5F9"
CARD = "#FFFFFF"
BORDER = "#E2E8F0"
TEXT = "#0F172A"
MUTED = "#64748B"
SOFT = "#94A3B8"

PRIMARY = "#0E7C86"
PRIMARY_HOVER = "#0B6870"
PRIMARY_SOFT = "#E0F2F1"
ACCENT = "#2DD4BF"
AMBER = "#D97706"
AMBER_SOFT = "#FEF3C7"
GREEN = "#15803D"
GREEN_SOFT = "#DCFCE7"
RED = "#B91C1C"
RED_SOFT = "#FEE2E2"
BLUE = "#1D4ED8"
BLUE_SOFT = "#DBEAFE"
VIOLET = "#6D28D9"
VIOLET_SOFT = "#EDE9FE"
SLATE_SOFT = "#F1F5F9"

STATE_COLORS = {
    SatRequestState.PENDING: (BLUE, BLUE_SOFT),
    SatRequestState.STALLED: (AMBER, AMBER_SOFT),
    SatRequestState.READY: (VIOLET, VIOLET_SOFT),
    SatRequestState.DOWNLOADED: (GREEN, GREEN_SOFT),
    SatRequestState.EMPTY: (MUTED, SLATE_SOFT),
    SatRequestState.FAILED: (RED, RED_SOFT),
    SatRequestState.CANCELLED: (MUTED, SLATE_SOFT),
}

# Escala para el mapa de cobertura (de pocos a muchos XML).
HEAT = ("#CCEFEC", "#99DFD9", "#5CC9C0", "#22A89F", "#0E7C86", "#0A5C63")

# ----------------------------------------------------------------------
# Íconos (Segoe Fluent Icons en Windows 11, MDL2 en Windows 10)
# ----------------------------------------------------------------------

ICONS = {
    "home": "",
    "download": "",
    "report": "",
    "diot": "\ue9d5",
    "taxes": "\ue8ef",
    "vat": "\ue94c",
    "xml": "\ue8a5",
    "company": "",
    "clock": "",
    "settings": "",
    "refresh": "",
    "folder": "",
    "play": "",
    "check": "",
    "warning": "",
    "error": "",
    "add": "",
    "delete": "",
    "calendar": "",
    "key": "",
    "sync": "",
    "excel": "",
    "info": "",
    "retry": "",
    "search": "",
    "shield": "",
    "cloud": "\ue753",
    "power": "",
}

_icon_family: str | None = None


def icon_family() -> str:
    global _icon_family
    if _icon_family is None:
        families = set(QFontDatabase.families())
        _icon_family = next(
            (f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families),
            "",
        )
    return _icon_family


def icon_font(size: int = 14) -> QFont:
    font = QFont(icon_family())
    font.setPixelSize(size)
    return font


def glyph(name: str) -> str:
    return ICONS.get(name, "") if icon_family() else ""


def ui_font(size: int = 10, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont("Segoe UI Variable Text")
    if font.family() not in QFontDatabase.families():
        font = QFont("Segoe UI")
    font.setPointSizeF(size)
    font.setWeight(weight)
    return font


def display_font(size: int = 18, weight: QFont.Weight = QFont.Weight.DemiBold) -> QFont:
    font = QFont("Segoe UI Variable Display")
    if font.family() not in QFontDatabase.families():
        font = QFont("Segoe UI")
    font.setPointSizeF(size)
    font.setWeight(weight)
    return font


def shadow(widget: QWidget, blur: int = 24, alpha: int = 28, dy: int = 4) -> None:
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, dy)
    effect.setColor(QColor(15, 23, 42, alpha))
    widget.setGraphicsEffect(effect)


def app_icon() -> QIcon:
    """Ícono dibujado: cuadro con degradado y flecha de descarga."""

    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        gradient = QLinearGradient(0, 0, size, size)
        gradient.setColorAt(0, QColor(ACCENT))
        gradient.setColorAt(1, QColor(PRIMARY))
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, size, size), size * 0.24, size * 0.24)
        painter.fillPath(path, gradient)

        pen_width = max(1.5, size * 0.09)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("white"))
        s = size
        # Flecha
        arrow = QPainterPath()
        arrow.moveTo(s * 0.44, s * 0.20)
        arrow.lineTo(s * 0.56, s * 0.20)
        arrow.lineTo(s * 0.56, s * 0.48)
        arrow.lineTo(s * 0.70, s * 0.48)
        arrow.lineTo(s * 0.50, s * 0.68)
        arrow.lineTo(s * 0.30, s * 0.48)
        arrow.lineTo(s * 0.44, s * 0.48)
        arrow.closeSubpath()
        painter.drawPath(arrow)
        # Bandeja
        painter.drawRoundedRect(
            QRectF(s * 0.22, s * 0.74, s * 0.56, pen_width), pen_width / 2, pen_width / 2
        )
        painter.end()
        icon.addPixmap(pixmap)
    return icon


ASSETS = Path(__file__).resolve().parent / "assets"
_DOWN = (ASSETS / "chevron-down.svg").as_posix()
_UP = (ASSETS / "chevron-up.svg").as_posix()
_DOWN_LIGHT = (ASSETS / "chevron-down-light.svg").as_posix()

STYLESHEET = f"""
QWidget {{
    color: {TEXT};
    font-family: "Segoe UI Variable Text", "Segoe UI";
    font-size: 10pt;
}}
QMainWindow, #content, #page {{ background: {BG}; }}
QScrollArea, QScrollArea > QWidget > QWidget#page {{ background: {BG}; }}

/* ---------- Barra lateral ---------- */
#sidebar {{ background: {INK}; }}
#brandName {{ color: white; font-size: 13pt; font-weight: 600; }}
#brandTag {{ color: {SIDEBAR_TEXT}; font-size: 8.5pt; }}
#sidebarLabel {{ color: #5F7690; font-size: 8pt; font-weight: 600; letter-spacing: 1px; }}
#navButton {{
    background: transparent; color: {SIDEBAR_TEXT}; border: none;
    text-align: left; padding: 6px 14px; border-radius: 10px; font-size: 10.5pt;
}}
#navButton:hover {{ background: {INK_2}; color: white; }}
#navButton:checked {{ background: {INK_ACTIVE}; color: white; font-weight: 600; }}
#companyBox, #companyBox:focus {{
    background: {INK_2}; border: 1px solid #22405F; border-radius: 10px;
    color: white; padding: 8px 10px;
}}
#companyBox QAbstractItemView {{ background: white; color: {TEXT}; }}
#sidebarFoot {{ color: #5F7690; font-size: 8.5pt; }}
#statusDot {{ color: {ACCENT}; }}

/* ---------- Contenido ---------- */
#pageTitle {{ font-size: 20pt; font-weight: 600; }}
#pageSubtitle {{ color: {MUTED}; font-size: 10pt; }}
#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
#cardTitle {{ font-size: 12pt; font-weight: 600; }}
#cardHint, #muted {{ color: {MUTED}; }}
#kpiValue {{ font-size: 22pt; font-weight: 600; }}
#kpiLabel {{ color: {MUTED}; font-size: 9pt; font-weight: 600; }}
#kpiSub {{ color: {MUTED}; font-size: 9pt; }}

QPushButton {{
    background: white; border: 1px solid {BORDER}; border-radius: 9px;
    padding: 8px 16px; font-weight: 600;
}}
QPushButton:hover {{ border-color: {PRIMARY}; color: {PRIMARY}; }}
QPushButton:disabled {{ color: {SOFT}; border-color: {BORDER}; background: {SLATE_SOFT}; }}
QPushButton#primary {{ background: {PRIMARY}; color: white; border: none; }}
QPushButton#primary:hover {{ background: {PRIMARY_HOVER}; color: white; }}
QPushButton#primary:disabled {{ background: #9CC9CD; color: white; }}
QPushButton#danger {{ color: {RED}; }}
QPushButton#danger:hover {{ border-color: {RED}; }}
QPushButton#chip {{
    border-radius: 13px; padding: 5px 14px; font-weight: 500; background: {SLATE_SOFT};
    border: 1px solid transparent;
}}
QPushButton#chip:checked {{ background: {PRIMARY_SOFT}; color: {PRIMARY}; border-color: {PRIMARY}; }}
QPushButton#link {{ border: none; background: transparent; color: {PRIMARY}; padding: 2px 4px; }}
QPushButton#link:hover {{ text-decoration: underline; }}

QLineEdit, QComboBox {{
    background: white; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 10px;
    min-height: 20px;
}}
QDateEdit, QTimeEdit, QSpinBox {{
    background: white; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 4px 6px 10px;
    min-height: 20px;
}}
QComboBox::drop-down, QDateEdit::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow, QDateEdit::down-arrow {{ image: url({_DOWN}); width: 12px; height: 12px; }}
#companyBox::down-arrow {{ image: url({_DOWN_LIGHT}); }}
QSpinBox::up-button, QTimeEdit::up-button {{
    subcontrol-origin: border; subcontrol-position: top right; border: none; width: 22px;
    background: transparent;
}}
QSpinBox::down-button, QTimeEdit::down-button {{
    subcontrol-origin: border; subcontrol-position: bottom right; border: none; width: 22px;
    background: transparent;
}}
QSpinBox::up-arrow, QTimeEdit::up-arrow {{ image: url({_UP}); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QTimeEdit::down-arrow {{ image: url({_DOWN}); width: 10px; height: 10px; }}
QLineEdit:focus, QDateEdit:focus, QTimeEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border-color: {PRIMARY};
}}
QCheckBox, QRadioButton {{ spacing: 8px; }}

QTableView {{
    background: white; border: none; gridline-color: transparent;
    selection-background-color: {PRIMARY_SOFT}; selection-color: {TEXT};
    alternate-background-color: #FAFBFD;
}}
QHeaderView::section {{
    background: white; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER};
    padding: 8px 10px; font-weight: 600; font-size: 9pt;
}}
QPlainTextEdit {{
    background: #0F1E2E; color: #D6E2EE; border-radius: 10px; padding: 10px;
    font-family: "Cascadia Mono", "Consolas"; font-size: 9pt;
}}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ width: 10px; background: transparent; }}
QScrollBar::handle:vertical {{ background: #CBD5E1; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QProgressBar {{
    border: none; background: {SLATE_SOFT}; border-radius: 4px; height: 8px; text-align: center;
}}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 4px; }}
QToolTip {{ background: {INK}; color: white; border: none; padding: 6px; }}
#toast {{
    background: {INK}; color: white; border-radius: 10px; padding: 10px 16px;
}}
"""

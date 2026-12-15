"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/widgets.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Piezas reutilizables de las pantallas: tarjetas, encabezados, indicadores,
    etiquetas de estado, avisos y tareas en segundo plano.
===============================================================================
"""

from __future__ import annotations

import traceback
from typing import Callable

from PySide6.QtCore import (
    QObject,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from ui import theme


class IconLabel(QLabel):
    def __init__(self, name: str, size: int = 16, color: str = theme.MUTED, parent=None) -> None:
        super().__init__(theme.glyph(name), parent)
        self.setFont(theme.icon_font(size))
        self._base = f"font-family: '{theme.icon_family()}'; font-size: {size}px;"
        self.setStyleSheet(f"{self._base} color: {color}; background: transparent;")
        self.setFixedWidth(size + 8)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)


class Card(QFrame):
    def __init__(self, title: str = "", hint: str = "", parent=None, padding: int = 20) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding - 2, padding, padding)
        self.body.setSpacing(12)
        theme.shadow(self, blur=18, alpha=16, dy=2)

        if title:
            head = QHBoxLayout()
            head.setSpacing(8)
            title_label = QLabel(title)
            title_label.setObjectName("cardTitle")
            head.addWidget(title_label)
            head.addStretch()
            self.head = head
            self.body.addLayout(head)
            if hint:
                hint_label = QLabel(hint)
                hint_label.setObjectName("cardHint")
                hint_label.setWordWrap(True)
                self.body.addWidget(hint_label)


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = "", parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = QLabel(title)
        self.title.setObjectName("pageTitle")
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setWordWrap(True)
        texts.addWidget(self.title)
        texts.addWidget(self.subtitle)
        layout.addLayout(texts, 1)

        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        layout.addLayout(self.actions)


class KpiCard(Card):
    def __init__(self, icon: str, label: str, color: str = theme.PRIMARY, parent=None) -> None:
        super().__init__(parent=parent, padding=18)
        self.body.setSpacing(6)

        top = QHBoxLayout()
        badge = IconLabel(icon, 16, color)
        badge.setFixedSize(34, 34)
        tint = QColor(color)
        badge.setStyleSheet(
            f"{badge._base} color: {color}; background: rgba({tint.red()},{tint.green()},{tint.blue()},28);"
            "border-radius: 10px;"
        )
        top.addWidget(badge)
        top.addSpacing(4)
        caption = QLabel(label.upper())
        caption.setObjectName("kpiLabel")
        top.addWidget(caption, 1)
        self.body.addLayout(top)

        self.value = QLabel("—")
        self.value.setObjectName("kpiValue")
        self.sub = QLabel("")
        self.sub.setObjectName("kpiSub")
        self.sub.setWordWrap(True)
        self.body.addWidget(self.value)
        self.body.addWidget(self.sub)

    def set(self, value: str, sub: str = "", color: str | None = None) -> None:
        self.value.setText(value)
        self.sub.setText(sub)
        self.value.setStyleSheet(f"color: {color};" if color else "")


class PillDelegate(QStyledItemDelegate):
    """Dibuja el texto de la celda como etiqueta de color (estado)."""

    COLOR_ROLE = Qt.ItemDataRole.UserRole + 1

    def paint(self, painter: QPainter, option, index) -> None:
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(theme.PRIMARY_SOFT))

        text = index.data() or ""
        colors = index.data(self.COLOR_ROLE) or (theme.MUTED, theme.SLATE_SOFT)
        if not text:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = theme.ui_font(8.5, theme.QFont.Weight.DemiBold)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        width = metrics.horizontalAdvance(text) + 20
        height = 22
        rect = QRect(
            option.rect.x() + 8,
            option.rect.y() + (option.rect.height() - height) // 2,
            width,
            height,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors[1]))
        painter.drawRoundedRect(rect, 11, 11)
        painter.setPen(QColor(colors[0]))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        metrics = QFontMetrics(theme.ui_font(8.5, theme.QFont.Weight.DemiBold))
        width = metrics.horizontalAdvance(index.data() or "") + 36
        return QSize(width, 36)


class Toast(QLabel):
    """Aviso breve en la esquina inferior de la ventana."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setWordWrap(True)
        self.setMaximumWidth(460)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, kind: str = "info", seconds: int = 5) -> None:
        colors = {
            "info": theme.INK,
            "ok": theme.GREEN,
            "warn": theme.AMBER,
            "error": theme.RED,
        }
        self.setStyleSheet(f"background: {colors.get(kind, theme.INK)};")
        self.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        self.move(parent.width() - self.width() - 28, parent.height() - self.height() - 28)
        self.raise_()
        self.show()
        self._timer.start(seconds * 1000)


# ----------------------------------------------------------------------
# Tareas en segundo plano
# ----------------------------------------------------------------------


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Job(QRunnable):
    def __init__(self, function: Callable[[], object]) -> None:
        super().__init__()
        self.function = function
        self.signals = _Signals()

    def run(self) -> None:
        try:
            try:
                result = self.function()
            except Exception as error:  # se muestra al usuario
                traceback.print_exc()
                self.signals.failed.emit(str(error) or error.__class__.__name__)
            else:
                self.signals.done.emit(result)
        except RuntimeError:
            pass  # la ventana ya se cerró: nadie espera el resultado


_running: set[_Job] = set()


def run_in_background(
    function: Callable[[], object],
    on_done: Callable[[object], None] | None = None,
    on_error: Callable[[str], None] | None = None,
) -> None:
    job = _Job(function)
    job.setAutoDelete(False)
    _running.add(job)

    def finish(*_):
        _running.discard(job)

    if on_done:
        job.signals.done.connect(on_done)
    if on_error:
        job.signals.failed.connect(on_error)
    job.signals.done.connect(finish)
    job.signals.failed.connect(finish)
    QThreadPool.globalInstance().start(job)

"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/date_field.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Campo de fecha que se puede escribir completo (dd/mm/aaaa) o elegir en
    un calendario. Una fecha inválida o fuera de rango no se acepta y el
    campo regresa a la fecha anterior.
===============================================================================
"""

from __future__ import annotations

from PySide6.QtCore import QDate, QEvent, QLocale, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCalendarWidget,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import theme

FORMAT = "dd/MM/yyyy"


class _CalendarPopup(QFrame):
    picked = Signal(QDate)

    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.calendar = QCalendarWidget()
        self.calendar.setLocale(QLocale(QLocale.Language.Spanish, QLocale.Country.Mexico))
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.clicked.connect(self._pick)
        self.calendar.activated.connect(self._pick)
        layout.addWidget(self.calendar)

    def _pick(self, value: QDate) -> None:
        self.picked.emit(value)
        self.hide()


class DateField(QWidget):
    dateChanged = Signal(QDate)
    """Cambió la fecha (por el usuario o por el programa)."""

    edited = Signal(QDate)
    """El usuario escribió o eligió una fecha."""

    rejected = Signal(str)
    """El usuario escribió algo que no se aceptó; trae el motivo."""

    entered = Signal()
    """El usuario presionó Enter con una fecha aceptada."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._date = QDate.currentDate()
        self._minimum = QDate(2000, 1, 1)
        self._maximum = QDate(2100, 12, 31)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.edit = QLineEdit()
        self.edit.setInputMask("00/00/0000;_")
        self.edit.setFixedWidth(112)
        self.edit.setToolTip("Escriba la fecha (dd/mm/aaaa) o elíjala en el calendario")
        self.edit.editingFinished.connect(self._typed)
        self.edit.returnPressed.connect(self._enter)
        self.edit.installEventFilter(self)
        layout.addWidget(self.edit)

        self.button = QToolButton()
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setToolTip("Elegir en el calendario")
        glyph = theme.glyph("calendar")
        self.button.setText(glyph or "▾")
        if glyph:
            self.button.setFont(theme.icon_font(14))
        self.button.setStyleSheet(
            f"QToolButton {{ border: none; background: transparent; color: {theme.MUTED};"
            "padding: 0 6px; }}"
            f"QToolButton:hover {{ color: {theme.PRIMARY}; }}"
        )
        self.button.clicked.connect(self._open_calendar)
        layout.addWidget(self.button)

        self._popup = _CalendarPopup(self)
        self._popup.picked.connect(self._picked)
        self._show()

    def eventFilter(self, watched, event) -> bool:
        # Al entrar al campo se selecciona todo: se escribe la fecha completa encima.
        if watched is self.edit and event.type() == QEvent.Type.FocusIn:
            QTimer.singleShot(0, self.edit, self.edit.selectAll)
        return super().eventFilter(watched, event)

    # -- interfaz parecida a QDateEdit ------------------------------------

    def date(self) -> QDate:
        return self._date

    def setDate(self, value: QDate) -> None:
        value = self._clamp(value)
        changed = value != self._date
        self._date = value
        self._show()
        if changed:
            self.dateChanged.emit(value)

    def setMinimumDate(self, value: QDate) -> None:
        self._minimum = value
        if self._date < value:
            self.setDate(value)

    def setMaximumDate(self, value: QDate) -> None:
        self._maximum = value
        if self._date > value:
            self.setDate(value)

    def minimumDate(self) -> QDate:
        return self._minimum

    def maximumDate(self) -> QDate:
        return self._maximum

    def go_next(self, other: "DateField") -> None:
        """Con Enter se pasa a la otra fecha."""

        self.entered.connect(lambda: other.edit.setFocus(Qt.FocusReason.TabFocusReason))

    # -- internos ---------------------------------------------------------

    def _enter(self) -> None:
        if self._typed():
            self.entered.emit()

    def _clamp(self, value: QDate) -> QDate:
        return max(self._minimum, min(value, self._maximum))

    def _show(self) -> None:
        self.edit.setText(self._date.toString(FORMAT))
        self.edit.setStyleSheet("")

    def _typed(self) -> bool:
        """Toma lo escrito; False si la fecha no se aceptó."""

        text = self.edit.text()
        value = QDate.fromString(text, FORMAT)

        if text == self._date.toString(FORMAT):
            return True

        if not value.isValid():
            self._reject(f"La fecha {text} no existe; use dd/mm/aaaa.")
            return False
        if value < self._minimum:
            self._reject(f"La fecha no puede ser antes del {self._minimum.toString(FORMAT)}.")
            return False
        if value > self._maximum:
            self._reject(f"La fecha no puede ser después del {self._maximum.toString(FORMAT)}.")
            return False

        self.setDate(value)
        self.edited.emit(value)
        return True

    def _reject(self, reason: str) -> None:
        self._show()
        self.edit.setStyleSheet(f"border-color: {theme.RED};")
        self.rejected.emit(reason)

    def _picked(self, value: QDate) -> None:
        if value < self._minimum or value > self._maximum:
            self._reject("Esa fecha está fuera del rango permitido.")
            return
        self.setDate(value)
        self.edited.emit(value)

    def _open_calendar(self) -> None:
        calendar = self._popup.calendar
        calendar.setMinimumDate(self._minimum)
        calendar.setMaximumDate(self._maximum)
        calendar.setSelectedDate(self._date)
        self._popup.adjustSize()
        self._popup.move(self.mapToGlobal(QPoint(0, self.height() + 4)))
        self._popup.show()
        calendar.setFocus()

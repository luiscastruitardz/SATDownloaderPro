"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/downloads.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Descargar: elegir periodo y qué bajar con un clic; la app pide al SAT,
    verifica y descarga sola. Tabla de solicitudes con su estado.
===============================================================================
"""

from __future__ import annotations

import os
from datetime import date, datetime

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from models.enums import DownloadDirection, RequestType, SatRequestState
from ui import logic, theme
from ui.date_field import DateField
from ui.filters import FilterRow
from ui.widgets import Card, PageHeader, PillDelegate

FILTERS = {
    "Todas": None,
    "En proceso": {SatRequestState.PENDING, SatRequestState.READY},
    "Atoradas": {SatRequestState.STALLED},
    "Descargadas": {SatRequestState.DOWNLOADED},
    "Sin información o rechazadas": {SatRequestState.EMPTY, SatRequestState.FAILED},
    "Canceladas": {SatRequestState.CANCELLED},
}

COLUMNS = ("Solicitada", "Qué", "Periodo", "Estado", "CFDI", "Última consulta", "Siguiente consulta",
           "Detalle")


def _qdate(value: date) -> QDate:
    return QDate(value.year, value.month, value.day)


def _pydate(value: QDate) -> date:
    return date(value.year(), value.month(), value.day())


class DownloadsPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window
        self._requests = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)
        layout.addWidget(
            PageHeader(
                "WebService del SAT",
                "Elija el periodo y qué necesita. La app pide al SAT, verifica cada "
                "pocos minutos y descarga sola; puede seguir trabajando mientras tanto.",
            )
        )
        layout.addWidget(self._new_request_card())
        layout.addWidget(self._requests_card(), 1)

    # ------------------------------------------------------------------
    # Nueva descarga
    # ------------------------------------------------------------------

    def _new_request_card(self) -> Card:
        card = Card("Nueva descarga")
        grid = QVBoxLayout()
        grid.setSpacing(14)

        # Periodo
        row = QHBoxLayout()
        row.setSpacing(8)
        caption = QLabel("Periodo")
        caption.setFixedWidth(90)
        caption.setStyleSheet("font-weight: 600;")
        row.addWidget(caption)
        self.chips = QButtonGroup(self)
        for name in (*logic.presets(date.today()), "Personalizado"):
            chip = QPushButton(name)
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self.chips.addButton(chip)
            row.addWidget(chip)
        self.chips.buttonClicked.connect(self._preset)
        row.addSpacing(16)
        self.start = DateField()
        self.end = DateField()
        self.start.go_next(self.end)
        for widget, label in ((self.start, "Del"), (self.end, "al")):
            widget.setMaximumDate(QDate.currentDate())
            widget.rejected.connect(self._rejected)
            text = QLabel(label)
            text.setObjectName("muted")
            row.addWidget(text)
            row.addWidget(widget)
        # La fecha final nunca es anterior a la inicial; al cambiar la inicial
        # a mano, la final toma la misma fecha.
        self.start.dateChanged.connect(lambda value: self.end.setMinimumDate(value))
        self.start.edited.connect(self._start_edited)
        self.end.edited.connect(lambda _: self._custom())
        row.addStretch()
        grid.addLayout(row)

        # Qué
        row = QHBoxLayout()
        row.setSpacing(18)
        caption = QLabel("Qué bajar")
        caption.setFixedWidth(90)
        caption.setStyleSheet("font-weight: 600;")
        row.addWidget(caption)
        self.received = QCheckBox("Recibidos")
        self.received.setChecked(True)
        self.issued = QCheckBox("Emitidos")
        row.addWidget(self.received)
        row.addWidget(self.issued)
        row.addSpacing(30)
        self.xml = QRadioButton("XML")
        self.xml.setChecked(True)
        self.metadata = QRadioButton("Metadata")
        kind = QButtonGroup(self)
        kind.addButton(self.xml)
        kind.addButton(self.metadata)
        row.addWidget(self.xml)
        row.addWidget(self.metadata)
        row.addStretch()
        for widget in (self.received, self.issued, self.xml, self.metadata):
            widget.toggled.connect(self._update_preview)
        grid.addLayout(row)

        # Filtros
        row = QHBoxLayout()
        caption = QLabel("Filtrar")
        caption.setFixedWidth(90)
        caption.setStyleSheet("font-weight: 600;")
        row.addWidget(caption)
        self.filters = FilterRow()
        self.filters.changed.connect(self._update_preview)
        row.addWidget(self.filters, 1)
        grid.addLayout(row)

        # Resumen y botón
        row = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setObjectName("muted")
        row.addWidget(self.preview, 1)
        self.submit = QPushButton("  Descargar")
        self.submit.setObjectName("primary")
        self.submit.setMinimumWidth(170)
        self.submit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.submit.clicked.connect(self._submit)
        row.addWidget(self.submit)
        grid.addLayout(row)

        card.body.addLayout(grid)

        default = next(chip for chip in self.chips.buttons() if chip.text() == "Mes anterior")
        default.setChecked(True)
        self._preset(default)
        return card

    def _preset(self, button) -> None:
        period = logic.presets(date.today()).get(button.text())
        if period is None:
            return
        self.start.setDate(_qdate(period[0]))
        self.end.setDate(_qdate(period[1]))
        self._update_preview()

    def _start_edited(self, value: QDate) -> None:
        self.end.setDate(value)
        self._custom()

    def _rejected(self, reason: str) -> None:
        self.window.toast.show_message(reason, "warn")

    def _custom(self) -> None:
        for chip in self.chips.buttons():
            if chip.text() == "Personalizado":
                chip.setChecked(True)
        self._update_preview()

    def _planned(self):
        directions = []
        if self.received.isChecked():
            directions.append(DownloadDirection.RECEIVED)
        if self.issued.isChecked():
            directions.append(DownloadDirection.ISSUED)
        kind = RequestType.XML if self.xml.isChecked() else RequestType.METADATA
        start, end = _pydate(self.start.date()), _pydate(self.end.date())
        if not self.ctx.rfc or not directions or end < start:
            return []
        return logic.build_requests(
            self.ctx.rfc, start, end, directions, kind,
            document_type=self.filters.document_type(),
            counterpart=self.filters.rfc(),
        )

    def _update_preview(self) -> None:
        start, end = _pydate(self.start.date()), _pydate(self.end.date())
        problems = []
        if not self.ctx.rfc:
            problems.append("Primero agregue una e.firma en «Empresas y e.firma».")
        if end < start:
            problems.append("La fecha final es anterior a la inicial.")
        if end > date.today():
            problems.append("La fecha final no puede ser después de hoy.")
        if not (self.received.isChecked() or self.issued.isChecked()):
            problems.append("Marque Recibidos, Emitidos o ambos.")
        if self.filters.problem():
            problems.append(self.filters.problem())

        if problems:
            self.preview.setText(" ".join(problems))
            self.preview.setStyleSheet(f"color: {theme.RED};")
            self.submit.setEnabled(False)
            return

        planned = self._planned()
        used_up = sum(1 for p in planned if logic.uses_left(self.ctx.store, p) == 0)
        last = sum(1 for p in planned if logic.uses_left(self.ctx.store, p) == 1)

        months = len(logic.split_by_month(start, end))
        text = f"Se mandarán {len(planned)} solicitud(es) al SAT"
        if months > 1 and self.xml.isChecked():
            text += f" (el periodo se parte en {months} meses para no topar con el límite del SAT)"
        elif months > 1:
            text += " (la metadata de todo el periodo va en una sola solicitud)"
        if self.filters.describe():
            text += "; " + self.filters.describe()
        text += "."
        if end == date.today():
            text += (
                " Hoy se pide hasta la hora en que presione «Descargar»; lo que se timbre "
                "después se baja en otra descarga."
            )
        if last:
            text += f" {last} ya se pidió una vez: será su última oportunidad."
        if used_up:
            text += f" {used_up} ya agotó sus 2 oportunidades y se omitirá; cambie el periodo."
        self.preview.setText(text)
        self.preview.setStyleSheet(f"color: {theme.AMBER if (last or used_up) else theme.MUTED};")
        self.submit.setEnabled(len(planned) > used_up)

    def _submit(self) -> None:
        planned = self._planned()
        allowed = [p for p in planned if logic.uses_left(self.ctx.store, p) > 0]
        last = [p for p in allowed if logic.uses_left(self.ctx.store, p) == 1]

        if last:
            answer = QMessageBox.question(
                self,
                "Última oportunidad con el SAT",
                f"{len(last)} de estas solicitudes ya se pidió una vez con los mismos datos. "
                "El SAT solo acepta 2 veces los mismos datos de por vida.\n\n"
                "¿Usar la última oportunidad?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                allowed = [p for p in allowed if p not in last]

        if not allowed:
            return
        self.ctx.submit(allowed)
        self.window.toast.show_message(
            f"Enviando {len(allowed)} solicitud(es) al SAT…", "info", 3
        )

    # ------------------------------------------------------------------
    # Solicitudes
    # ------------------------------------------------------------------

    def _requests_card(self) -> Card:
        card = Card("Solicitudes")
        self.filter = QComboBox()
        self.filter.addItems(FILTERS)
        self.filter.setMinimumWidth(230)
        self.filter.currentIndexChanged.connect(self.refresh)
        card.head.addWidget(self.filter)

        self.verify_button = QPushButton("Verificar ahora")
        self.retry_button = QPushButton("Pedir de nuevo")
        self.cancel_button = QPushButton("Cancelar solicitud")
        self.folder_button = QPushButton("Abrir carpeta")
        for button in (self.verify_button, self.retry_button, self.cancel_button, self.folder_button):
            button.setEnabled(False)
            card.head.addWidget(button)
        self.verify_button.clicked.connect(self._verify)
        self.retry_button.clicked.connect(self._retry)
        self.cancel_button.clicked.connect(self._cancel)
        self.cancel_button.setToolTip("La app deja de revisarla y de descargarla.")
        self.folder_button.clicked.connect(self._open_folder)
        self.retry_button.setToolTip(
            "Pide el mismo periodo como solicitud nueva (útil si se atoró o falló)."
        )

        self.model = QStandardItemModel(0, len(COLUMNS))
        self.model.setHorizontalHeaderLabels(COLUMNS)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setItemDelegateForColumn(3, PillDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setMinimumHeight(320)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.selectionModel().selectionChanged.connect(self._selection)
        card.body.addWidget(self.table)
        return card

    def refresh(self) -> None:
        self._update_preview()
        selected = self._selected()  # antes de cambiar la lista: puede haber renglones nuevos
        wanted = FILTERS[self.filter.currentText()]
        self._requests = [
            r for r in self.ctx.store.list_requests()
            if r.rfc == self.ctx.rfc and (wanted is None or r.state in wanted)
        ]

        self.model.removeRows(0, self.model.rowCount())
        now = datetime.now()
        for request in self._requests:
            kind = "XML" if request.request_type is RequestType.XML else "Metadata"
            period = (
                logic.fmt_date(request.start_at)
                if request.start_at.date() == request.end_at.date()
                else f"{logic.fmt_date(request.start_at)} – {logic.fmt_date(request.end_at)}"
            )
            state = QStandardItem(request.state.label)
            state.setData(theme.STATE_COLORS[request.state], PillDelegate.COLOR_ROLE)
            next_check = (
                logic.relative_day(request.next_check_at, now)
                if request.state.is_open else ""
            )
            values = [
                QStandardItem(logic.fmt_datetime(request.created_at)),
                QStandardItem(f"{logic.SIDE_FOLDER[request.direction]} {kind}"),
                QStandardItem(period),
                state,
                QStandardItem(f"{request.cfdi_count:,}" if request.cfdi_count else ""),
                QStandardItem(logic.relative_day(request.last_check_at, now)),
                QStandardItem(next_check),
                QStandardItem(request.sat_message),
            ]
            values[-1].setToolTip(f"IdSolicitud: {request.request_id}\n{request.sat_message}")
            self.model.appendRow(values)

        for column in range(len(COLUMNS) - 1):
            self.table.resizeColumnToContents(column)
        if selected is not None:
            for row, request in enumerate(self._requests):
                if request.request_id == selected.request_id:
                    self.table.selectRow(row)
        self._selection()

    def _selected(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows or rows[0].row() >= len(self._requests):
            return None
        return self._requests[rows[0].row()]

    def _selection(self, *_) -> None:
        request = self._selected()
        self.verify_button.setEnabled(bool(request and request.state.is_open))
        self.retry_button.setEnabled(
            bool(request and request.state in (SatRequestState.STALLED, SatRequestState.FAILED))
        )
        self.cancel_button.setEnabled(bool(request and request.state.is_open))
        self.folder_button.setEnabled(request is not None)

    def _verify(self) -> None:
        request = self._selected()
        if request:
            self.ctx.verify(request.request_id)

    def _retry(self) -> None:
        request = self._selected()
        if request is None:
            return
        parameters = logic.retry_parameters(request)
        answer = QMessageBox.question(
            self,
            "Pedir de nuevo",
            f"Se pedirá otra vez {logic.describe_request(request)} como solicitud nueva.\n"
            "La anterior se sigue revisando por si el SAT la termina; los XML no se duplican.\n\n"
            "¿Continuar?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.ctx.submit([parameters])

    def _cancel(self) -> None:
        request = self._selected()
        if request is None or not request.state.is_open:
            return
        answer = QMessageBox.question(
            self,
            "Cancelar solicitud",
            f"La app dejará de revisar y descargar {logic.describe_request(request)}.\n\n"
            "El SAT no permite cancelar solicitudes: allá sigue contando como una de las "
            "2 oportunidades de ese periodo. Los XML que ya se bajaron se quedan.\n\n"
            "¿Cancelarla?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.ctx.store.cancel_request(request.request_id, datetime.now()):
            self.window.toast.show_message("Solicitud cancelada.", "ok")
        self.ctx.data_changed.emit()

    def _open_folder(self) -> None:
        request = self._selected()
        if request is None:
            return
        base = self.ctx.workspace.cfdi_folder
        if request.request_type is RequestType.XML:
            folder = base / logic.SIDE_FOLDER[request.direction] / request.rfc / f"{request.start_at:%Y-%m}"
        else:
            side = "RecibidosMetadata" if request.direction is DownloadDirection.RECEIVED else "EmitidosMetadata"
            folder = base / side / request.rfc / f"{request.start_at:%Y-%m}"
        while not folder.exists() and folder != base.parent:
            folder = folder.parent
        if folder.exists():
            os.startfile(str(folder))  # noqa: S606


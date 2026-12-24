"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/schedule.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Descarga automática diaria: hora, qué bajar, estado de la tarea de
    Windows y bitácora de la última corrida.
===============================================================================
"""

from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import QTime, Qt
from PySide6.QtGui import QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHeaderView,
    QTableView,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from core import scheduled_task
from sat.schedule import ScheduleSettings, runs_on
from ui import logic, theme
from ui.widgets import Card, PageHeader, run_in_background

KINDS = (
    ("RECIBIDOS", "XML", "XML recibidos"),
    ("EMITIDOS", "XML", "XML emitidos"),
    ("RECIBIDOS", "METADATA", "Metadata recibidos"),
    ("EMITIDOS", "METADATA", "Metadata emitidos"),
)

LOG_LINES = 60

HISTORY_COLUMNS = ("Día", "Descarga programada", "Recibidos", "Emitidos", "Detalle")


class SchedulePage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)
        layout.addWidget(
            PageHeader(
                "Descarga automática",
                "Windows corre la descarga de lunes a sábado aunque la app esté cerrada; lo del "
                "sábado y el domingo se baja el lunes. "
                "Si la computadora estaba apagada a esa hora, corre en cuanto se encienda.",
            )
        )

        row = QHBoxLayout()
        row.setSpacing(18)
        row.addWidget(self._settings_card(), 3)
        row.addWidget(self._status_card(), 2)
        layout.addLayout(row)

        layout.addWidget(self._history_card())

        log = Card("Bitácora de la última corrida")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(260)
        log.body.addWidget(self.log)
        layout.addWidget(log)
        layout.addStretch()

    def _history_card(self) -> Card:
        card = Card(
            "Validación por día (últimos 30 días)",
            "Por cada día: si corrió la descarga programada y si los XML de ese día quedaron "
            "completos, por WebService o por Descarga masiva. El número es cuántos XML hay "
            "guardados con esa fecha de emisión.",
        )
        self.history_model = QStandardItemModel(0, len(HISTORY_COLUMNS))
        self.history_model.setHorizontalHeaderLabels(HISTORY_COLUMNS)
        self.history = QTableView()
        self.history.setModel(self.history_model)
        self.history.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history.setAlternatingRowColors(True)
        self.history.verticalHeader().setVisible(False)
        self.history.setWordWrap(False)
        self.history.setMinimumHeight(330)
        card.body.addWidget(self.history)
        return card

    def _load_history(self) -> None:
        self.history_model.setRowCount(0)
        if not self.ctx.rfc:
            return
        colors = {
            logic.COMPLETE: theme.GREEN,
            logic.IN_PROGRESS: theme.BLUE,
            logic.PARTIAL: theme.AMBER,
            logic.MISSING: theme.RED,
            logic.UNCONFIRMED: theme.MUTED,
            logic.TOMORROW: theme.MUTED,
            logic.MONDAY: theme.MUTED,
        }
        try:
            log_text = self.ctx.workspace.log_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            log_text = ""
        checks = logic.day_history(
            self.ctx.store, self.ctx.rfc, date.today(), log_text=log_text,
            scheduled=self.ctx.workspace.schedule_settings(),
        )
        for check in checks:
            run = QStandardItem(check.run)
            if check.run_ok is True:
                run.setForeground(QColor(theme.GREEN))
            elif check.run_ok is False:
                run.setForeground(QColor(
                    theme.AMBER if "avisos" in check.run or logic.INTERRUPTED in check.run else theme.RED
                ))
            else:
                run.setForeground(QColor(theme.MUTED))
            cells = [QStandardItem(logic.fmt_date(check.day)), run]
            for state, count in ((check.received, check.received_count), (check.issued, check.issued_count)):
                item = QStandardItem(f"{state} · {count} XML")
                item.setForeground(QColor(colors[state]))
                cells.append(item)
            cells.append(QStandardItem(check.detail))
            self.history_model.appendRow(cells)

        header = self.history.horizontalHeader()
        for column in range(len(HISTORY_COLUMNS) - 1):
            self.history.resizeColumnToContents(column)
            self.history.setColumnWidth(column, self.history.columnWidth(column) + 24)
        header.setSectionResizeMode(len(HISTORY_COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)

    def _settings_card(self) -> Card:
        card = Card("Qué y cuándo")
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        self.hour = QTimeEdit()
        self.hour.setDisplayFormat("HH:mm")
        form.addRow("Hora", self.hour)

        self.days = QSpinBox()
        self.days.setRange(1, 31)
        self.days.setSuffix(" días")
        form.addRow("Cada día pide los últimos", self.days)

        self.sweep = QSpinBox()
        self.sweep.setRange(1, 28)
        self.sweep.setPrefix("a partir del día ")
        form.addRow("Repaso del mes anterior", self.sweep)
        for field in (self.hour, self.days, self.sweep):
            field.setFixedWidth(200)

        self.companies_box = QWidget()
        self.companies_layout = QVBoxLayout(self.companies_box)
        self.companies_layout.setContentsMargins(0, 0, 0, 0)
        self.companies_layout.setSpacing(6)
        self.company_boxes: dict[str, QCheckBox] = {}
        form.addRow("Empresas", self.companies_box)

        kinds = QWidget()
        kinds_layout = QHBoxLayout(kinds)
        kinds_layout.setContentsMargins(0, 0, 0, 0)
        kinds_layout.setSpacing(14)
        self.kind_boxes = {}
        for direction, kind, text in KINDS:
            box = QCheckBox(text)
            kinds_layout.addWidget(box)
            self.kind_boxes[(direction, kind)] = box
        kinds_layout.addStretch()
        form.addRow("Qué bajar", kinds)
        card.body.addLayout(form)

        hint = QLabel(
            "El repaso vuelve a pedir el mes anterior completo una vez al mes, para recoger "
            "facturas que los proveedores timbran con días de atraso."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        card.body.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.remove_button = QPushButton("Quitar programación")
        self.remove_button.setObjectName("danger")
        self.remove_button.clicked.connect(self._remove)
        self.save_button = QPushButton("Guardar y programar")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self._save)
        buttons.addWidget(self.remove_button)
        buttons.addWidget(self.save_button)
        card.body.addLayout(buttons)
        return card

    def _status_card(self) -> Card:
        card = Card("Estado en Windows")
        self.state = QLabel("Consultando…")
        self.state.setStyleSheet("font-size: 15pt; font-weight: 600;")
        self.detail = QLabel("")
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        card.body.addWidget(self.state)
        card.body.addWidget(self.detail)
        card.body.addStretch()
        buttons = QHBoxLayout()
        self.run_button = QPushButton("Correr ahora")
        self.run_button.clicked.connect(self._run_now)
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(self.refresh)
        buttons.addWidget(self.run_button)
        buttons.addWidget(refresh)
        buttons.addStretch()
        card.body.addLayout(buttons)
        return card

    # ------------------------------------------------------------------

    def refresh(self) -> None:
        saved = self.ctx.companies()
        settings = self.ctx.workspace.schedule_settings() or ScheduleSettings(
            rfcs=[item.rfc for item in saved]
        )
        self._fill_companies(saved, settings.rfcs)
        hour, minute = (int(part) for part in settings.hour.split(":"))
        self.hour.setTime(QTime(hour, minute))
        self.days.setValue(settings.lookback_days)
        self.sweep.setValue(settings.sweep_day)
        for key, box in self.kind_boxes.items():
            box.setChecked(key in [tuple(k) for k in settings.kinds])
        self.save_button.setEnabled(bool(saved))
        self._load_log()
        self._load_history()
        self._load_status()

    def _fill_companies(self, saved, chosen: list[str]) -> None:
        while self.companies_layout.count():
            item = self.companies_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.company_boxes = {}

        if not saved:
            empty = QLabel("Agregue una e.firma en «Empresas y e.firma».")
            empty.setObjectName("muted")
            self.companies_layout.addWidget(empty)
            return

        for item in saved:
            box = QCheckBox(f"{item.rfc}  ·  {item.name}")
            box.setChecked(item.rfc in chosen)
            self.companies_layout.addWidget(box)
            self.company_boxes[item.rfc] = box

    def _load_status(self) -> None:
        settings = self.ctx.workspace.schedule_settings()
        self.remove_button.setEnabled(settings is not None)
        if settings is None:
            self.state.setText("Apagada")
            self.state.setStyleSheet(f"font-size: 15pt; font-weight: 600; color: {theme.MUTED};")
            self.detail.setText("Elija la hora y qué bajar, y presione «Guardar y programar».")
            self.run_button.setEnabled(False)
            return

        self.state.setText("Consultando…")

        def done(status) -> None:
            now = datetime.now()
            if not status.exists:
                self.state.setText("Falta en Windows")
                self.state.setStyleSheet(f"font-size: 15pt; font-weight: 600; color: {theme.RED};")
                self.detail.setText("La configuración existe pero la tarea no. Presione «Guardar y programar».")
                self.run_button.setEnabled(False)
                return

            running = status.state.lower() == "running"
            self.state.setText("Corriendo ahora" if running else f"Activa · {settings.hour}")
            self.state.setStyleSheet(f"font-size: 15pt; font-weight: 600; color: {theme.GREEN};")
            label = "Empresa" if len(settings.rfcs) == 1 else "Empresas"
            lines = [f"{label}: {', '.join(settings.rfcs)}"]
            if status.next_run:
                lines.append(f"Próxima corrida: {logic.next_download(status.next_run, now)}")
            if status.last_run:
                result = {True: "terminó bien", False: f"terminó con código {status.last_result}", None: ""}[status.last_ok]
                lines.append(f"Última corrida: {logic.relative_day(status.last_run, now)} {result}".strip())
            self.detail.setText("\n".join(lines))
            self.run_button.setEnabled(not running)

        def failed(message: str) -> None:
            self.state.setText("Sin respuesta de Windows")
            self.detail.setText(message)

        run_in_background(scheduled_task.status, done, failed)

    def _load_log(self) -> None:
        path = self.ctx.workspace.log_file
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            self.log.setPlainText("Todavía no hay corridas registradas.")
            return
        self.log.setPlainText("\n".join(lines[-LOG_LINES:]))
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    # ------------------------------------------------------------------

    def _settings(self) -> ScheduleSettings:
        kinds = [key for key, box in self.kind_boxes.items() if box.isChecked()]
        if not kinds:
            raise ValueError("Marque al menos una cosa para bajar.")
        rfcs = [rfc for rfc, box in self.company_boxes.items() if box.isChecked()]
        if not rfcs:
            raise ValueError("Marque al menos una empresa.")
        return ScheduleSettings(
            rfcs=rfcs,
            hour=self.hour.time().toString("HH:mm"),
            lookback_days=self.days.value(),
            sweep_day=self.sweep.value(),
            kinds=kinds,
        )

    def _save(self) -> None:
        try:
            settings = self._settings()
            settings.validate()
        except ValueError as error:
            self.window.toast.show_message(str(error), "error")
            return

        workspace = self.ctx.workspace

        def job():
            workspace.save_schedule(settings)
            scheduled_task.register(settings.hour)

        def done(_) -> None:
            self.window.toast.show_message(
                f"Listo: de lunes a sábado a las {settings.hour} para {', '.join(settings.rfcs)}.", "ok"
            )
            self.refresh()

        def failed(message: str) -> None:
            self.window.toast.show_message(message, "error", 8)
            self.refresh()

        self.save_button.setEnabled(False)
        run_in_background(job, done, failed)

    def _remove(self) -> None:
        answer = QMessageBox.question(
            self,
            "Quitar programación",
            "La descarga diaria dejará de correr. Lo ya descargado no se toca.\n\n¿Quitarla?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        workspace = self.ctx.workspace

        def job():
            status = scheduled_task.status()
            if status.exists:
                scheduled_task.unregister()
            workspace.clear_schedule()

        def done(_) -> None:
            self.window.toast.show_message("Descarga automática quitada.", "ok")
            self.refresh()

        run_in_background(job, done, lambda message: self.window.toast.show_message(message, "error", 8))

    def _run_now(self) -> None:
        if not runs_on(date.today()):
            self.window.toast.show_message(
                "Los domingos no se descarga; lo de hoy se baja el lunes. Si lo necesita ya, "
                "pídalo en WebService o en Descarga masiva.", "info", 8
            )
            return

        def done(_) -> None:
            self.window.toast.show_message(
                "Corriendo en segundo plano. La bitácora se actualiza al presionar «Actualizar».", "ok"
            )
            self._load_status()

        self.run_button.setEnabled(False)
        run_in_background(
            scheduled_task.run_now,
            done,
            lambda message: self.window.toast.show_message(message, "error", 8),
        )

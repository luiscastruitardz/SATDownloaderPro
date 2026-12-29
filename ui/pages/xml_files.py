"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/xml_files.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    XML Descargados: los recibidos y emitidos de la empresa, por mes, con el
    estatus de validación de cada uno y qué está mal. Lo que el contador
    revisa se acepta con una nota y deja de salir como alerta.

    Las reglas están en reports/xml_rules.py. La app solo señala: no cancela
    ni rechaza facturas en el SAT.
===============================================================================
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections import Counter
from datetime import date
from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from core import consultation, xml_service
from core.network_folder import why_not_ready
from reports import xml_review, xml_rules
from reports.tax_sources import plain
from reports.xml_review import ISSUED, RECEIVED, Review, Row
from ui import logic, theme
from ui.pages.diot import money
from ui.pages.reports import reports_folder
from ui.widgets import Card, PageHeader, run_in_background

ALL = "Todos"
WITH_POLICY = "Con póliza"
PAYROLL = "N"
FILTER_ROOM = 50
"""Orillas y flecha de cada filtro."""
COMPARED_LINES = 6
"""Comparaciones contra contabilidad que se muestran abajo de la lista."""
STATE, WRONG, DAY, SUPPLIER, TOTAL, POLICY = range(6)
COLUMNS = ("Estatus", "Qué está mal", "Fecha", "Proveedor", "Total", "Póliza", "RFC", "Tipo", "Serie", "Folio", "Folio fiscal", "Método", "Forma", "Estado SAT")
WIDTHS = (165, 270, 115, 230, 105, 190, 125, 75, 60, 110, 290, 65, 60, 100)
COLORS = {
    xml_review.OK: theme.GREEN, xml_review.ACCEPTED: theme.GREEN, xml_review.REVIEW: theme.AMBER, xml_review.FIX: theme.RED,
    xml_rules.NOTE: theme.GREEN, xml_review.CANCELLED: theme.MUTED, xml_review.UNCHECKED: theme.MUTED,
}


def matches(row: Row, words: list[str]) -> bool:
    """¿Están todas las palabras en el folio, RFC, nombre, conceptos o en lo que está mal?"""

    xml = row.xml
    text = plain(" ".join((xml.uuid, xml.issuer, xml.issuer_name, xml.receiver, xml.receiver_name, xml.series + xml.folio, row.incidences, row.wrong, row.note, row.policy,
                           *(description for _, description, _ in xml.concepts))))
    return all(word in text for word in words)


def cells(row: Row, issued: bool) -> tuple[str, ...]:
    """Lo que se ve de un XML, en el orden de COLUMNS."""

    xml = row.xml
    rfc, name = (xml.receiver, xml.receiver_name) if issued else (xml.issuer, xml.issuer_name)
    return (row.state, row.incidences or (f"Nota: {row.note}" if row.note else ""), xml_review.long_day(xml.issued), name or xml.path.name,
            money(row.total), row.policy, rfc, xml_review.KINDS.get(xml.kind, xml.kind), xml.series, xml.folio, xml.uuid, xml.method, xml.form, row.sat)


def sort_rows(rows: list[Row], column: int, down: bool, issued: bool) -> list[Row]:
    """La lista ordenada por una columna; lo que no tiene dato queda siempre al final."""

    def key(row: Row):
        if column == STATE:
            return xml_review.STATES.index(row.state)
        if column == DAY:
            return row.xml.issued
        if column == TOTAL:
            return row.total
        # Los números dentro del texto cuentan como números: F9 va antes que F10.
        return [(0, int(part), "") if part.isdecimal() else (1, 0, part)
                for part in re.split(r"(\d+)", plain(cells(row, issued)[column])) if part]

    keyed = [(key(row), row) for row in rows]
    full = [pair for pair in keyed if pair[0] is not None and pair[0] != []]
    full.sort(key=lambda pair: pair[0], reverse=down)
    return [row for _, row in full] + [row for value, row in keyed if value is None or value == []]


class XmlModel(QAbstractTableModel):
    """La lista completa: solo se arman las filas que se ven, así baja sin páginas."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows: list[Row] = []
        self.issued = False
        self.order: tuple[int, bool] | None = None
        """Columna por la que se ordena y si es de mayor a menor; sin ella, el orden de siempre."""

    def show(self, rows: list[Row], issued: bool) -> None:
        self.beginResetModel()
        self.rows, self.issued = rows, issued
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802 - nombre de Qt
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802 - nombre de Qt
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802 - nombre de Qt
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            name = "Cliente" if section == SUPPLIER and self.issued else COLUMNS[section]
            return f"{name}  {'▼' if self.order[1] else '▲'}" if self.order and self.order[0] == section else name
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.ToolTipRole:
            return "Doble clic para ordenar por este título; otro doble clic invierte el orden y el tercero lo quita."
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return cells(self.rows[index.row()], self.issued)[index.column()]
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == POLICY and self.rows[index.row()].policy == xml_review.NO_POLICY:
            return QBrush(QColor(theme.RED))
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == STATE:
            return QBrush(QColor(COLORS[self.rows[index.row()].state]))
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() == TOTAL:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        return None


class _Progress(QObject):
    message = Signal(str)


class AcceptDialog(QDialog):
    """Nota con la que se aceptan una o varias facturas."""

    def __init__(self, rows: list[Row], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Autorizar OK")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        one = f"la factura de {rows[0].xml.issuer_name or rows[0].xml.path.name}" if len(rows) == 1 else f"{len(rows)} facturas"
        text = QLabel(f"Va a autorizar {one}:")
        text.setWordWrap(True)
        layout.addWidget(text)
        reasons = QLabel("\n".join(f"• {name} ({count})" for name, count in xml_review.by_rule(rows)))
        reasons.setObjectName("muted")
        reasons.setWordWrap(True)
        layout.addWidget(reasons)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Por qué se autoriza (por ejemplo: es refacción, no servicio)")
        layout.addWidget(self.note)
        names = sorted({row.xml.issuer_name for row in rows if any(issue.rule.level == xml_rules.REVIEW for issue in row.issues)})
        self.supplier = QCheckBox("Autorizar igual las demás facturas de " + (names[0] if len(names) == 1 else "esos proveedores") + ", también las que lleguen")
        self.supplier.setToolTip("Solo para lo que dice «Revisar». Lo que dice «Corregir» se autoriza factura por factura.")
        self.supplier.setVisible(bool(names))
        layout.addWidget(self.supplier)
        buttons = QDialogButtonBox()
        self.accept_button = buttons.addButton("Autorizar OK", QDialogButtonBox.ButtonRole.AcceptRole)
        self.accept_button.setObjectName("primary")
        self.accept_button.setEnabled(False)
        buttons.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        self.note.textChanged.connect(lambda value: self.accept_button.setEnabled(bool(value.strip())))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def _labelled(note: str) -> str:
    """«Bancos: …» con el nombre del dato en negritas."""

    name, _, text = note.partition(": ")
    return f"<b>{escape(name)}:</b> {escape(text)}"


class XmlFilesPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window
        self.review: Review | None = None
        self.shown: list[Row] = []
        """Lo que pasa los filtros."""
        self._loaded: tuple | None = None
        self._loading: tuple | None = None
        self._stale = False
        """Llegaron XML mientras se leía."""
        self._progress = _Progress(self)
        self._progress.message.connect(lambda text: self._say(text, theme.MUTED))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(18)
        layout.addWidget(PageHeader(
            "XML Descargados",
            "Cada XML recibido se valida al descargarse: OK si todo está bien, o qué está mal si algo falla.",
        ))
        layout.addWidget(self._source_card())
        layout.addWidget(self._list_card(), 1)

        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(250)
        self._typing.timeout.connect(self._filter)
        self.search.textChanged.connect(lambda _: self._typing.start())
        self.received.toggled.connect(self._side_changed)
        self.year.currentIndexChanged.connect(lambda _: self._load())
        self.months.currentItemChanged.connect(lambda *_: self._filter())
        for box in (self.state, self.kind, self.sat, self.method, self.rule, self.policy):
            box.currentIndexChanged.connect(lambda _: self._filter())
        self.alerts.toggled.connect(lambda _: self._filter())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._show_detail())
        self.table.doubleClicked.connect(lambda _: self._open_file())
        ctx.xml_validated.connect(self._new_files)
        self._show_detail()

    # -- armado --------------------------------------------------------

    def _source_card(self) -> Card:
        card = Card(padding=16)
        row = QHBoxLayout()
        row.setSpacing(18)
        sides = QVBoxLayout()
        self.received, self.issued = QRadioButton(RECEIVED), QRadioButton(ISSUED)
        self.received.setChecked(True)
        sides.addWidget(self.received)
        sides.addWidget(self.issued)
        sides.addStretch()
        row.addLayout(sides)
        years = QVBoxLayout()
        self.year = QComboBox()
        years.addWidget(self.year)
        years.addStretch()
        row.addLayout(years)
        self.months = QListWidget()
        self.months.setFixedSize(150, 112)
        row.addWidget(self.months)
        texts = QVBoxLayout()
        self.summary, self.sources = QLabel(""), QLabel("")
        self.sources.setObjectName("muted")
        for label in (self.summary, self.sources):
            label.setWordWrap(True)
            texts.addWidget(label)
        texts.addStretch()
        row.addLayout(texts, 1)
        buttons = QVBoxLayout()
        self.reload = QPushButton("Validar otra vez")
        self.reload.setToolTip("Vuelve a leer la carpeta, el Excel de Bancos y la metadata.")
        self.reload.clicked.connect(lambda: self._load(True))
        self.export = QPushButton("Exportar Excel")
        self.export.setToolTip("Lo que se ve con los filtros elegidos, con el fundamento y qué pedir a cada proveedor.")
        self.export.clicked.connect(self._export)
        buttons.addWidget(self.reload)
        buttons.addWidget(self.export)
        buttons.addStretch()
        row.addLayout(buttons)
        card.body.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        card.body.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        card.body.addWidget(self.status)
        return card

    def _list_card(self) -> Card:
        card = Card(padding=16)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar folio fiscal, RFC, nombre, folio o concepto")
        self.search.setClearButtonEnabled(True)
        self.state, self.rule, self.policy, self.kind, self.sat, self.method = (QComboBox() for _ in range(6))
        for box, first, values in (
            (self.state, "Estatus", xml_review.STATES), (self.kind, "Tipo", xml_review.KINDS.values()),
            (self.sat, "SAT", (xml_review.VALID, xml_review.CANCELLED, xml_review.NO_METADATA)), (self.method, "Método", ("PUE", "PPD")),
            (self.policy, "Póliza", (WITH_POLICY, xml_review.NO_POLICY)),
        ):
            box.addItem(first, "")
            for value in values:
                box.addItem(value, value)
        if self.ctx.profile.restricted:
            self.kind.removeItem(self.kind.findData(xml_review.KINDS[PAYROLL]))
        self.rule.addItem("Qué está mal", "")
        self.rule.view().setMinimumWidth(270)  # la lista abierta muestra los nombres completos
        self.rule.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.search.setMinimumWidth(180)
        self.alerts = QCheckBox("Solo con alertas")
        self.alerts.setChecked(True)
        # El buscador va en su propio renglón: con todos los filtros no cabía en una ventana chica.
        finder = QHBoxLayout()
        finder.setSpacing(8)
        finder.addWidget(self.search, 1)
        finder.addWidget(self.alerts)
        card.body.addLayout(finder)
        for widget in (self.state, self.rule, self.policy, self.kind, self.sat, self.method):
            # Se angostan hasta su nombre para que todo quepa en una sola línea.
            widget.setMinimumWidth(widget.fontMetrics().horizontalAdvance(widget.itemText(0)) + FILTER_ROOM)
            widget.setToolTip(f"Filtrar por {widget.itemText(0)}")
            tools.addWidget(widget)
        self.accept_rows = QPushButton("Autorizar OK")
        self.accept_rows.setObjectName("primary")
        self.accept_rows.setToolTip("Autoriza las facturas seleccionadas: su estatus pasa a «OK (aceptada)».")
        self.undo = QPushButton("Quitar aceptación")
        self.open_file = QPushButton("Ver archivo xml")
        self.accept_rows.clicked.connect(self._accept)
        self.undo.clicked.connect(self._undo)
        self.open_file.clicked.connect(self._open_file)
        for button in (self.accept_rows, self.undo):
            button.setVisible(not consultation.only_reads(self.ctx))  # solo el administrador autoriza
        for button in (self.accept_rows, self.undo, self.open_file):
            tools.addWidget(button)
        tools.addStretch()
        card.body.addLayout(tools)

        self.model = XmlModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.horizontalHeader().setSectionsClickable(False)  # un clic no selecciona toda la lista
        self.table.horizontalHeader().sectionDoubleClicked.connect(self._sort_by)
        for column, width in enumerate(WIDTHS):
            self.table.setColumnWidth(column, width)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setMinimumHeight(330)
        card.body.addWidget(self.table, 1)

        self.count = QLabel("")
        self.count.setObjectName("muted")
        card.body.addWidget(self.count)

        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.body.addWidget(self.detail)
        return card

    # -- cargar --------------------------------------------------------

    def _side(self) -> str:
        return RECEIVED if self.received.isChecked() else ISSUED

    def _key(self) -> tuple:
        return self.ctx.rfc, self._side(), self.year.currentData()

    def refresh(self) -> None:
        if not self.isVisible():
            return  # se lee al abrir la sección
        if problem := why_not_ready(self.ctx):
            if not self._loading:
                self._forget(problem)
            return
        years = logic.coverage_years(self.ctx.workspace.cfdi_folder, self.ctx.rfc, date.today()) if self.ctx.rfc else [date.today().year]
        if years != [self.year.itemData(index) for index in range(self.year.count())]:
            chosen = self.year.currentData()
            self.year.blockSignals(True)
            self.year.clear()
            for year in years:
                self.year.addItem(str(year), year)
            self.year.setCurrentIndex(max(self.year.findData(chosen), 0))
            self.year.blockSignals(False)
        if self._key() != self._loaded:
            self._load()

    def _side_changed(self) -> None:
        # Los emitidos no se validan todavía: con el filtro de alertas saldría vacío.
        self.alerts.blockSignals(True)
        self.alerts.setChecked(self.received.isChecked())
        self.alerts.blockSignals(False)
        self._load()

    def _new_files(self, rfc: str) -> None:
        if rfc != self.ctx.rfc:
            return
        self._loaded = None
        if self._loading:
            self._stale = True
        elif self.isVisible():
            self._load(True)

    def _load(self, force: bool = False) -> None:
        key = self._key()
        if not key[0]:
            self._forget("Agregue una empresa.")
            return
        if self._loading:
            return  # al terminar se revisa si cambió lo elegido
        if problem := why_not_ready(self.ctx):
            self._forget(problem)
            return
        if key == self._loaded and not force:
            return
        if key != self._loaded:
            self._forget("")
        self._loading, self._stale = key, False
        self.progress.show()
        self.reload.setEnabled(False)
        self._say("Leyendo XML… La primera vez puede tardar alrededor de un minuto; después son segundos.", theme.MUTED)
        workspace, started, report = self.ctx.workspace, time.monotonic(), self._progress.message.emit

        def finish() -> bool:
            """¿Sigue siendo lo que se pidió?"""

            self._loading = None
            self.progress.hide()
            self.reload.setEnabled(True)
            if key != self._key() or self._stale:
                self._load(True)
                return False
            return True

        def done(review: Review) -> None:
            if not finish():
                return
            if self.ctx.profile.restricted:  # en los equipos de pólizas no se ven los sueldos
                review.rows = [row for row in review.rows if row.xml.kind != PAYROLL]
            self.review, self._loaded = review, key
            if review.moved:
                self.ctx.notice.emit(f"Se apartaron {review.moved}. Están en la carpeta Apartados, no se borró nada.", "warn")
            seconds = time.monotonic() - started
            verb = "validados" if key[1] == RECEIVED else "leídos"
            self._say(f"{len(review.rows):,} XML de {key[2]} {verb} en {seconds:.0f} s.", theme.GREEN)
            self._fill_months()
            self._fill_rules()
            self._filter()

        def failed(message: str) -> None:
            if finish():
                self._say(f"No se pudieron leer: {message}", theme.RED)

        run_in_background(lambda: xml_service.review(workspace, *key, progress=report, tidy=True), done, failed)

    def _forget(self, text: str) -> None:
        self.review, self._loaded = None, None
        self.months.blockSignals(True)
        self.months.clear()
        self.months.blockSignals(False)
        self._say(text, theme.MUTED)
        self._filter()

    def _say(self, text: str, color: str) -> None:
        self.status.setStyleSheet(f"color: {color};")
        self.status.setText(text)

    # -- filtros -------------------------------------------------------

    def _fill_months(self) -> None:
        current = self.months.currentItem()
        chosen = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.months.blockSignals(True)
        self.months.clear()
        for month in (ALL, *self.review.months):
            item = QListWidgetItem("Todo el año" if month == ALL else logic.month_label(month, long=True).split()[0].capitalize())
            item.setData(Qt.ItemDataRole.UserRole, month)
            self.months.addItem(item)
            if month == chosen:
                self.months.setCurrentItem(item)
        if self.months.currentItem() is None:
            self.months.setCurrentRow(min(1, self.months.count() - 1))  # el mes más reciente
        self.months.blockSignals(False)

    def _fill_rules(self) -> None:
        chosen = self.rule.currentData()
        used = {issue.incidence for row in self.review.rows for issue in row.issues}
        self.rule.blockSignals(True)
        self.rule.clear()
        self.rule.addItem("Qué está mal", "")
        for name in xml_rules.CATALOG:
            if name in used:
                self.rule.addItem(name, name)
        self.rule.setCurrentIndex(max(self.rule.findData(chosen), 0))
        self.rule.blockSignals(False)

    def _month_rows(self) -> list[Row]:
        item = self.months.currentItem()
        month = item.data(Qt.ItemDataRole.UserRole) if item else ALL
        return [row for row in self.review.rows if month in (ALL, row.month)] if self.review else []

    def _filter(self, keep_place: bool = False) -> None:
        rows = self._month_rows()
        words = plain(self.search.text()).split()
        kinds = {name: key for key, name in xml_review.KINDS.items()}
        state, sat, method, rule, kind, policy = (
            box.currentData() for box in (self.state, self.sat, self.method, self.rule, self.kind, self.policy))
        # Al elegir un estatus o la póliza, ese filtro manda sobre «Solo con alertas».
        only = self.alerts.isChecked() and not state and not policy
        self.shown = [
            row for row in rows
            if (not only or row.alert) and (not state or row.state == state) and (not sat or row.sat == sat)
            and (not method or row.xml.method == method) and (not kind or row.xml.kind == kinds[kind])
            and (not policy or (bool(row.policy) and (row.policy == xml_review.NO_POLICY) == (policy == xml_review.NO_POLICY)))
            and (not rule or any(issue.incidence == rule for issue in row.issues)) and (not words or matches(row, words))
        ]
        if self.model.order:
            self.shown = sort_rows(self.shown, *self.model.order, self.review is not None and self.review.side == ISSUED)
        elif only:
            self.shown.sort(key=lambda row: xml_rules.LEVELS.index(row.state))  # primero lo que hay que corregir
        if self.review:
            self.summary.setText(self._summary(rows))
            notes = [*self.review.notes, *([f"Archivos repetidos: {self.review.copies:,}, no se cuentan."] if self.review.copies else [])]
            self.sources.setText("<br>".join(_labelled(note) for note in notes))
        else:
            self.summary.setText("")
            self.sources.setText("")
        self._show_rows(keep_place)

    def _summary(self, rows: list[Row]) -> str:
        """Resumen del mes elegido; las alertas, en rojo."""

        if self.review.side == ISSUED:
            return f"<b>{len(rows):,} emitidos.</b> Su validación será la segunda etapa."
        count = Counter(row.state for row in rows)
        fine, wrong = count[xml_review.OK] + count[xml_review.ACCEPTED] + count[xml_rules.NOTE], count[xml_review.REVIEW] + count[xml_review.FIX]
        cancelled = f" · {count[xml_review.CANCELLED]:,} cancelado{'s' if count[xml_review.CANCELLED] > 1 else ''}" if count[xml_review.CANCELLED] else ""
        noted = f" ({count[xml_rules.NOTE]:,} con observaciones)" if count[xml_rules.NOTE] else ""
        text = f"<b>{len(rows):,} XML: {fine:,} OK{noted}{cancelled}</b>"
        if wrong:
            text += (f'<br><b style="color: {theme.RED};">{wrong:,} con alerta: {count[xml_review.FIX]:,} por corregir '
                     f"y {count[xml_review.REVIEW]:,} por revisar</b>")
        if visor := xml_review.visor_notice(rows):
            text += f'<br><b style="color: {theme.AMBER};">{visor}</b>'
        return text

    # -- tabla ---------------------------------------------------------

    def _show_rows(self, keep_place: bool = False) -> None:
        bar = self.table.verticalScrollBar()
        place = bar.value() if keep_place else 0
        self.model.show(self.shown, self.review is not None and self.review.side == ISSUED)
        bar.setValue(place)
        alerts = " con alertas" if self.alerts.isChecked() and not self.state.currentData() and not self.policy.currentData() else ""
        self.count.setText(f"{len(self.shown):,} comprobantes{alerts}")
        self.export.setEnabled(bool(self.shown))
        self._show_detail()

    def _sort_by(self, column: int) -> None:
        """Primero de menor a mayor (A a Z), luego al revés y al tercero vuelve al orden de siempre."""

        order = self.model.order
        if order is None or order[0] != column:
            self.model.order = (column, False)
        else:
            self.model.order = None if order[1] else (column, True)
        self._filter()

    def _selected(self) -> list[Row]:
        return [self.shown[index.row()] for index in self.table.selectionModel().selectedRows()]

    def _show_detail(self) -> None:
        rows = self._selected()
        self.accept_rows.setEnabled(any(row.issues and row.xml.uuid for row in rows))
        self.undo.setEnabled(any(row.accepted for row in rows))
        self.open_file.setEnabled(len(rows) == 1)
        if len(rows) != 1:
            self.detail.setText(f"{len(rows)} facturas seleccionadas." if rows else "Seleccione una factura para ver el detalle.")
            return
        row = rows[0]
        parts = [
            f'<b style="color: {COLORS[issue.rule.level]};">{issue.incidence}</b><br>{escape(issue.text)}.'
            f"<br>Fundamento: {issue.rule.law}.<br>Qué pedir: {issue.rule.ask}" for issue in row.issues]
        parts += [f"<b>Aceptada:</b> {escape(issue.text)}. Nota: {escape(row.note)}" for issue in row.accepted]
        empty = {xml_review.CANCELLED: "Cancelado en el SAT.", xml_review.UNCHECKED: "Los emitidos todavía no se validan."}
        parts = parts or [empty.get(row.state, "Todo está bien.")]
        if row.compared:
            more = len(row.compared) - COMPARED_LINES
            parts.append("<b>Contra contabilidad</b><br>" + "<br>".join(map(escape, row.compared[:COMPARED_LINES])) + (f"<br>y {more} facturas más." if more > 0 else ""))
        self.detail.setText("<br><br>".join(parts))

    # -- acciones ------------------------------------------------------

    def _accept(self) -> None:
        rows = [row for row in self._selected() if row.issues and row.xml.uuid]
        if not rows:
            return
        dialog = AcceptDialog(rows, self.window)
        if dialog.exec():
            self.save_accepted(rows, dialog.note.text().strip(), dialog.supplier.isChecked())

    def save_accepted(self, rows: list[Row], note: str, supplier: bool = False) -> None:
        def change(accepted) -> None:
            for row in rows:
                accepted.accept(row, note)
                if supplier:
                    accepted.accept(row, note, supplier=True)

        self._change(change, f"{len(rows)} factura(s) autorizada(s).")

    def _undo(self) -> None:
        rows = [row for row in self._selected() if row.accepted]
        self._change(lambda accepted: [accepted.undo(row) for row in rows], "Se quitó la aceptación.")

    def _change(self, action, text: str) -> None:
        if not self.review:
            return
        accepted = xml_service.accepted(self.ctx.workspace, self.review.rfc)
        try:
            action(accepted)
        except OSError as error:
            self._say(f"No se pudo guardar: {error}", theme.RED)
            return
        for row in self.review.rows:
            if row.issues or row.accepted:
                accepted.split(row)
        self._say(text, theme.GREEN)
        self._fill_months()
        self._fill_rules()
        self._filter(keep_place=True)

    def _open_file(self) -> None:
        rows = self._selected()
        if len(rows) == 1:
            subprocess.Popen(["explorer", "/select,", str(rows[0].xml.path)])  # noqa: S603, S607

    def _export(self) -> None:
        if not self.review or not self.shown:
            return
        item = self.months.currentItem()
        month = item.data(Qt.ItemDataRole.UserRole) if item else ALL
        period = str(self.review.year) if month == ALL else month
        title = f"XML {self.review.side.lower()} de {self.review.rfc}, {period}"
        output = reports_folder() / f"XML {self.review.side} {self.review.rfc} {period}.xlsx"
        rows, notes = list(self.shown), list(self.review.notes)
        self.export.setEnabled(False)
        self.progress.show()
        self._say("Creando el Excel…", theme.MUTED)

        def finish(text: str, color: str) -> None:
            self.progress.setVisible(self._loading is not None)
            self.export.setEnabled(bool(self.shown))
            self._say(text, color)

        def done(path) -> None:
            finish(f"Excel guardado: {path.name}", theme.GREEN)
            os.startfile(str(path))  # noqa: S606

        run_in_background(lambda: xml_review.write_excel(rows, title, output, notes), done,
                          lambda message: finish(f"No se pudo guardar (¿está abierto el Excel?): {message}", theme.RED))

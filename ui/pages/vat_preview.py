"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/vat_preview.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    «Previo de IVA», en la sección IVA: cuánto se pagaría si el mes cerrara en la fecha
    elegida. Suma a lo registrado en pólizas lo que ya se movió en el banco.

    En «Por cobrar» y «Por pagar» se marca lo que se espera cobrar o pagar
    antes del cierre, y arriba se ve cómo quedaría. Lo marcado se guarda.
===============================================================================
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import QDate, QObject, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core import consultation, xml_service
from core.network_folder import why_not_ready
from reports import vat_preview
from ui import theme
from ui.date_field import DateField
from ui.pages.diot import _item, _table, bank_file, bank_text, money
from ui.pages.taxes import taxes_folder
from ui.widgets import run_in_background

COLORS = {vat_preview.CONFIRM: (theme.AMBER, theme.AMBER_SOFT), vat_preview.NO_INVOICE: (theme.RED, theme.RED_SOFT)}


class _Steps(QObject):
    """Avance de la lectura, del hilo que lee a la ventana."""

    changed = Signal(str)


class _Cell(QTableWidgetItem):
    """Ordena por su valor, no por el texto: así las fechas y los importes quedan bien."""

    def __init__(self, value) -> None:
        number = isinstance(value, (Decimal, int))
        text = f"{value:%d/%m/%Y}" if isinstance(value, date) else money(value) if isinstance(value, Decimal) else str(value if value is not None else "")
        super().__init__(text)
        self.value = value
        self.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
        self.setToolTip(text)
        if number:
            self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other) -> bool:
        def key(value):
            return (value is None or value == "", value if isinstance(value, (Decimal, int, date)) else str(value or "").casefold())

        try:
            return key(self.value) < key(other.value)
        except TypeError:
            return str(self.value) < str(other.value)


class _Mark(_Cell):
    """Casilla para marcar una factura."""

    def __init__(self, uuid: str, marked: bool, only_reads: bool = False) -> None:
        super().__init__("")
        self.setData(Qt.ItemDataRole.UserRole, uuid)
        if not only_reads:
            self.setFlags(self.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        self.setCheckState(Qt.CheckState.Checked if marked else Qt.CheckState.Unchecked)
        self.setToolTip("Lo que se espera cobrar o pagar antes del cierre" if only_reads else "Marque lo que espera cobrar o pagar antes del cierre")

    def __lt__(self, other) -> bool:
        return self.checkState().value > other.checkState().value


class VatPreviewPanel(QWidget):
    def __init__(self, ctx, until: date | None = None, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.rfc = ctx.rfc
        self.result: vat_preview.Preview | None = None
        self.marked: set[str] = set()
        self._loading = False
        self._steps = _Steps()
        self._steps.changed.connect(lambda text: self._say(text, theme.MUTED))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.until = DateField()
        today = date.today()
        self.until.setMaximumDate(QDate(today.year, today.month, today.day))
        until = min(until or today, today)
        self.until.setDate(QDate(until.year, until.month, until.day))
        self.run = QPushButton("Calcular")
        self.run.setObjectName("primary")
        self.export = QPushButton("Exportar Excel")
        self.status = QLabel("")
        self.status.setWordWrap(True)
        for widget in (QLabel("Al día"), self.until, self.run):
            top.addWidget(widget)
        top.addWidget(self.status, 1)
        top.addWidget(self.export)
        layout.addLayout(top)

        self.books_label, self.summary, self.warning = QLabel(""), QLabel(""), QLabel("")
        self.books_label.setObjectName("muted")
        self.warning.setStyleSheet(f"color: {theme.AMBER};")
        for label in (self.books_label, self.summary, self.warning):
            label.setWordWrap(True)
            layout.addWidget(label)
        self.summary.setMinimumHeight(34)  # el total va en letra más grande
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.tabs = QTabWidget()
        self.tabs.setMinimumHeight(380)
        layout.addWidget(self.tabs, 1)

        self.until.dateChanged.connect(lambda _: self._date_changed())
        self.until.rejected.connect(lambda text: self._say(text, theme.RED))
        self.until.entered.connect(self._calculate)
        self.run.clicked.connect(self._calculate)
        self.export.clicked.connect(self._export)
        self._date_changed()

    # -- estado --------------------------------------------------------

    def refresh(self) -> None:
        """Otra empresa: se empieza de nuevo. La misma: se conserva lo calculado."""

        self.until.setMaximumDate(QDate.currentDate())
        if self.rfc != self.ctx.rfc:
            self.rfc = self.ctx.rfc
            self._say("", theme.MUTED)
            self._date_changed()
        else:
            self.books_label.setText(bank_text(bank_file(self.ctx, f"{self.day():%Y-%m}")))

    def day(self) -> date:
        value = self.until.date()
        return date(value.year(), value.month(), value.day())

    def _say(self, text: str, color: str) -> None:
        self.status.setStyleSheet(f"color: {color};")
        self.status.setText(text)

    def _date_changed(self) -> None:
        self.result = None
        self._show()

    # -- calcular ------------------------------------------------------

    def _calculate(self) -> None:
        if self._loading or not self.rfc:
            return
        if problem := why_not_ready(self.ctx):
            self._say(problem, theme.AMBER)
            return
        until = self.day()
        book = bank_file(self.ctx, f"{until:%Y-%m}")
        if not book:
            self._say("No se encontró el Excel de Bancos en la carpeta de la empresa.", theme.RED)
            return
        company = next((item.name for item in self.ctx.companies() if item.rfc == self.rfc), "")
        base, cache, rfc, steps = self.ctx.workspace.cfdi_folder, xml_service.cache(self.ctx.workspace), self.rfc, self._steps
        self._loading = True
        self.run.setEnabled(False)
        self.progress.show()

        def finish() -> None:
            self._loading = False
            self.run.setEnabled(True)
            self.progress.hide()

        def done(value: vat_preview.Preview) -> None:
            finish()
            if (rfc, value.until) != (self.rfc, self.day()):
                self._say("Cambió la empresa o la fecha: presione «Calcular».", theme.AMBER)
                return
            self.result = value
            self.marked = vat_preview.load_marks(consultation.saved(self.ctx, taxes_folder(rfc)), f"{until:%Y-%m}")
            self._say("Listo.", theme.GREEN)
            self._show()

        def failed(message: str) -> None:
            finish()
            self._say(f"No se pudo calcular: {message}", theme.RED)

        run_in_background(lambda: vat_preview.prepare(base, rfc, until, book, company, cache, steps.changed.emit), done, failed)

    # -- mostrar -------------------------------------------------------

    def _show(self) -> None:
        result = self.result
        self.export.setEnabled(result is not None)
        while self.tabs.count():
            old = self.tabs.widget(0)
            self.tabs.removeTab(0)
            old.deleteLater()
        self.books_label.setText(bank_text(bank_file(self.ctx, f"{self.day():%Y-%m}")))
        self.warning.setText("\n".join(result.warnings) if result else "")
        self.warning.setVisible(bool(result and result.warnings))
        self._show_summary()
        if result is None:
            return
        self.tabs.addTab(self._concepts(), "Resumen")
        self.tabs.addTab(self._grid(("Día", "IVA cobrado", "IVA acreditable", "Acumulado por pagar"), (120, 150, 150, 190), result.days()), "Por día")
        self._add_invoices("Por cobrar", "Cliente", result.receivable)
        self._add_invoices("Por pagar", "Proveedor", result.payable)
        self._add("Cobros sin póliza", ("Fecha", "Factura", "Cliente", "Cobrado", "IVA", "De dónde sale"), (100, 110, 330, 120, 110, 330),
                  [(one.day, one.reference, one.name, one.amount, one.vat, one.detail) for one in result.collected])
        self._add("Pagos sin póliza", ("Renglón", "Fecha", "Proveedor", "Factura", "Pagado", "IVA", "Cómo coincide"), (75, 100, 330, 170, 120, 110, 260),
                  [(one.row, one.day, one.name, one.folios, one.amount, one.vat, one.detail) for one in result.paid])
        self._add("Pagos por revisar", ("Situación", "Renglón", "Fecha", "Importe", "Factura posible", "IVA posible", "Detalle", "Descripción del banco"),
                  (125, 75, 100, 110, 260, 100, 480, 700),
                  [(one.kind, one.row, one.day, one.amount, " ".join(filter(None, (one.name, one.folios))), one.possible, one.detail, one.text)
                   for one in result.unsettled])
        self._add("Depósitos por revisar", ("Situación", "Renglón", "Fecha", "Importe", "Detalle", "Descripción del banco"),
                  (125, 75, 100, 110, 480, 700), [(one.kind, one.row, one.day, one.amount, one.detail, one.text) for one in result.deposits])
        for one in result.visor:
            page = self._grid(("Dónde está", "Fecha", "Póliza o factura", "Nombre", "Previo − visor", "Detalle"), (140, 100, 150, 380, 120, 480),
                              [(item.side, item.day, item.reference, item.name, item.vat, item.detail) for item in one.differences])
            self.tabs.addTab(page, f"Visor: {one.concept.lower().replace('iva', 'IVA')} ({len(one.differences)})")

    def _show_summary(self) -> None:
        result = self.result
        if result is None:
            self.summary.setText("Elija la fecha y presione «Calcular».")
            return
        color = theme.GREEN if result.net < 0 else theme.PRIMARY
        label = "IVA a favor" if result.net < 0 else "IVA por pagar"
        text = (f"{label} al {result.until:%d/%m/%Y}: <span style='color:{color}; font-size:18px'><b>${money(abs(result.net))}</b></span> "
                "antes de saldos a favor.")
        chosen = self._chosen()
        if chosen:
            total = result.projected(chosen)
            closing = f"saldría a favor en ${money(-total)}" if total < 0 else f"quedaría en ${money(total)}"
            text += f" Con lo marcado ({len(chosen)}) {closing}."
        self.summary.setText(text)

    def _chosen(self) -> set[str]:
        """Lo marcado que sigue pendiente: lo que ya se cobró o pagó sale solo de la lista."""

        return self.marked & {one.uuid for one in (*self.result.receivable, *self.result.payable)} if self.result else set()

    def _concepts(self) -> QTableWidget:
        lines = self.result.lines()
        table = _table(("Concepto", "Importe", "De dónde sale"), (0, 1, 2))
        for column, width in enumerate((430, 150, 420)):
            table.setColumnWidth(column, width)
        rows = list(lines)
        rows += [(f"{one.concept} según el visor del SAT", one.visor, f"Previo menos visor: {money(one.preview - one.visor)}", False)
                 for one in self.result.visor]
        table.setRowCount(len(rows))
        for index, (concept, value, origin, total) in enumerate(rows):
            for column, item in enumerate((_item(concept), _item(money(value), True), _item(origin))):
                if total:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                table.setItem(index, column, item)
        return table

    def _add(self, title: str, columns: tuple, widths: tuple, rows: list[tuple]) -> None:
        if rows:
            self.tabs.addTab(self._grid(columns, widths, rows), f"{title} ({len(rows)})")

    def _add_invoices(self, title: str, party: str, invoices: list[vat_preview.Invoice]) -> None:
        if not invoices:
            return
        rows = [(None, one.day, one.name, one.folio, one.method, one.total, one.pending, one.pending_vat) for one in invoices]

        def mark(table: QTableWidget) -> None:
            for index, one in enumerate(invoices):
                table.setItem(index, 0, _Mark(one.uuid, one.uuid in self.marked, consultation.only_reads(self.ctx)))
            if not consultation.only_reads(self.ctx):
                table.itemChanged.connect(self._marked)

        page = self._grid(("", "Fecha", party, "Factura", "Método", "Total", "Pendiente", "IVA"), (40, 100, 400, 140, 80, 130, 130, 120), rows, mark)
        self.tabs.addTab(page, f"{title} ({len(rows)})")

    @staticmethod
    def _grid(columns: tuple, widths: tuple, rows: list[tuple], prepare: Callable[[QTableWidget], None] = lambda _: None) -> QTableWidget:
        table = _table(columns, tuple(range(len(columns))))
        for column, width in enumerate(widths):
            table.setColumnWidth(column, width)
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, value in enumerate(row):
                item = _Cell(value)
                if column == 0 and value in COLORS:
                    color, soft = COLORS[value]
                    item.setForeground(QBrush(QColor(color)))
                    item.setBackground(QBrush(QColor(soft)))
                table.setItem(index, column, item)
        prepare(table)
        header = table.horizontalHeader()
        header.setSectionsClickable(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setToolTip("Doble clic en un título para ordenar")
        order: dict[int, bool] = {}

        def sort(column: int) -> None:
            down = order.get(column, False)
            order.clear()
            order[column] = not down
            table.sortItems(column, Qt.SortOrder.DescendingOrder if down else Qt.SortOrder.AscendingOrder)

        header.sectionDoubleClicked.connect(sort)
        return table

    def _marked(self, item: QTableWidgetItem) -> None:
        uuid = item.data(Qt.ItemDataRole.UserRole)
        if item.column() != 0 or not uuid or self.result is None:
            return
        (self.marked.add if item.checkState() == Qt.CheckState.Checked else self.marked.discard)(uuid)
        try:
            vat_preview.save_marks(taxes_folder(self.rfc), f"{self.result.until:%Y-%m}", self.marked)
        except OSError as error:
            self._say(f"No se pudo guardar lo marcado: {error}", theme.RED)
        self._show_summary()

    # -- Excel ---------------------------------------------------------

    def _export(self) -> None:
        if self.result is None:
            return
        until = self.result.until
        output = Path(taxes_folder(self.rfc)) / f"{until:%Y-%m}" / f"Previo de IVA {self.rfc} al {until:%Y%m%d}.xlsx"
        try:
            vat_preview.write_excel(self.result, self._chosen(), output)
        except OSError as error:
            self._say(f"No se pudo guardar (¿está abierto el Excel?): {error}", theme.RED)
            return
        self._say(f"Excel guardado: {output.name}", theme.GREEN)
        os.startfile(str(output))  # noqa: S606

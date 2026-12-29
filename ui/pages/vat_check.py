"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/vat_check.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    «Validar IVA», en la sección IVA. Por mes y año compara lo declarado
    contra los auxiliares de contabilidad (hojas IVA Acre, IVA Tras y Ret del
    Excel de Bancos), los XML y la DIOT.

    - Declaración presentada: los importes salen de su PDF.
    - Antes de presentar: se escriben los importes que se van a declarar.

    La app solo compara: no presenta ni modifica declaraciones.
===============================================================================
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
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
from reports import diot, resico, tax_return, tax_sources, taxes, vat_check, xml_review
from ui import logic, theme
from ui.pages.diot import _item, _table, bank_file, bank_text, diot_folder, money
from ui.pages.taxes import MISMATCHES, store_returns, taxes_folder
from ui.widgets import run_in_background

PRESENTED, BEFORE = "Declaración presentada", "Antes de presentar"
COLUMNS = ("Concepto", "Declarado", "Contabilidad", "XML o DIOT", "Declarado − contabilidad", "Declarado − XML o DIOT", "Estado")
AMOUNT = 1
COLORS = {
    vat_check.MATCHES: (theme.GREEN, theme.GREEN_SOFT), vat_check.TOGETHER: (theme.GREEN, theme.GREEN_SOFT),
    vat_check.REVIEW: (theme.RED, theme.RED_SOFT), vat_check.PENDING: (theme.AMBER, theme.AMBER_SOFT),
    vat_check.NO_AMOUNT: (theme.MUTED, theme.SLATE_SOFT),
}


class VatCheckPanel(QWidget):
    def __init__(self, ctx, month: str = "", blocked: Callable[[str], str] = lambda _: "", parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.rfc = ctx.rfc
        self._blocked = blocked
        """Por qué no se puede validar ese mes todavía."""
        self._seen: tax_return.TaxReturn | None = None
        self._years_of = ""
        """Empresa de la que ya se leyeron los años con XML."""
        month = month or f"{date.today().replace(day=1) - timedelta(days=1):%Y-%m}"  # el mes anterior es el que se presenta
        self.source: taxes.Taxes | None = None
        self.found: dict[str, list[taxes.Mismatch]] = {}
        self.resico: list[resico.Row] = []
        self.xml_warning = ""
        self.only_reads = consultation.only_reads(ctx)
        self.result: vat_check.Check | None = None
        self._loading = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.month, self.year, self.mode = QComboBox(), QComboBox(), QComboBox()
        for number, name in enumerate(diot.MONTHS, start=1):
            self.month.addItem(name.capitalize(), number)
        self._fill_years(int(month[:4]))
        self.month.setCurrentIndex(int(month[5:]) - 1)
        self.mode.addItems((PRESENTED, BEFORE))
        self.pick_return = QPushButton("Cargar declaración (PDF)…")
        self.pick_return.setToolTip("PDF de la declaración, normal o complementaria; no el acuse. Puede elegir varios.")
        self.pick_return.setVisible(not self.only_reads)
        self.run = QPushButton("Validar")
        self.run.setObjectName("primary")
        for widget in (QLabel("Mes"), self.month, QLabel("Año"), self.year, self.mode, self.pick_return):
            top.addWidget(widget)
        top.addStretch()
        top.addWidget(self.run)
        layout.addLayout(top)

        self.books_label, self.return_label, self.summary = QLabel(""), QLabel(""), QLabel("")
        for label in (self.books_label, self.return_label):
            label.setObjectName("muted")
            label.setWordWrap(True)
            layout.addWidget(label)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)

        self.table = _table(COLUMNS, tuple(range(len(COLUMNS))))
        for column, width in enumerate((320, 125, 130, 130, 175, 175, 125)):
            self.table.setColumnWidth(column, width)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        self.table.setMinimumHeight(260)
        self.notes, self.pending = QLabel(""), QLabel("")
        for label in (self.notes, self.pending):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setAlignment(Qt.AlignmentFlag.AlignTop)
            label.setContentsMargins(12, 12, 12, 12)
        page = QWidget()
        body = QVBoxLayout(page)
        body.setContentsMargins(0, 10, 0, 0)
        body.addWidget(self.table)
        body.addWidget(self.notes, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(page, "Resumen")
        self.tabs.addTab(self.pending, "Qué falta")
        layout.addWidget(self.tabs, 1)

        actions = QHBoxLayout()
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.export = QPushButton("Exportar Excel")
        actions.addWidget(self.status, 1)
        actions.addWidget(self.export)
        layout.addLayout(actions)

        self.month.currentIndexChanged.connect(lambda _: self._changed())
        self.year.currentIndexChanged.connect(lambda _: self._changed())
        self.mode.currentIndexChanged.connect(lambda _: self._compare())
        self.pick_return.clicked.connect(self._choose_returns)
        self.run.clicked.connect(self._validate)
        self.table.itemChanged.connect(self._typed)
        self.export.clicked.connect(self._export)
        self._changed()

    # -- estado --------------------------------------------------------

    def _fill_years(self, chosen: int) -> None:
        years = {chosen, date.today().year}
        if self.rfc and not why_not_ready(self.ctx):
            years.update(logic.coverage_years(self.ctx.workspace.cfdi_folder, self.rfc, date.today()))
            self._years_of = self.rfc
        self.year.blockSignals(True)
        self.year.clear()
        for year in sorted(years, reverse=True):
            self.year.addItem(str(year), year)
        self.year.setCurrentIndex(self.year.findData(chosen))
        self.year.blockSignals(False)

    def refresh(self) -> None:
        """Otra empresa: se empieza de nuevo. La misma: se conserva lo calculado."""

        if self.rfc != self.ctx.rfc:
            self.rfc = self.ctx.rfc
            self._fill_years(self.year.currentData())
            self._changed()
            return
        if self.rfc != self._years_of:
            self._fill_years(self.year.currentData())  # ya se pudo entrar a la carpeta de red
        if self._presented() != self._seen:
            self._compare()  # se cargó la declaración en otra sección
        else:
            self.books_label.setText(bank_text(bank_file(self.ctx, self.month_key())))

    def month_key(self) -> str:
        return f"{self.year.currentData():04d}-{self.month.currentData():02d}"

    def _folder(self) -> Path:
        """De dónde se lee la declaración y lo que se va a declarar."""

        return consultation.saved(self.ctx, taxes_folder(self.rfc))

    def _presented(self) -> tax_return.TaxReturn | None:
        return tax_return.merged(tax_return.load_returns(self._folder(), self.month_key()))

    def _changed(self) -> None:
        """Otro mes: se olvida lo calculado y se propone presentada o antes de presentar."""

        self.source, self.found = None, {}
        self.mode.blockSignals(True)
        self.mode.setCurrentText(PRESENTED if self._presented() else BEFORE)
        self.mode.blockSignals(False)
        self._say("", theme.MUTED)
        self._compare()

    def _say(self, text: str, color: str) -> None:
        self.status.setStyleSheet(f"color: {color};")
        self.status.setText(text)

    # -- leer ----------------------------------------------------------

    def _validate(self) -> None:
        month, rfc = self.month_key(), self.rfc
        if self._loading or not rfc:
            return
        if reason := why_not_ready(self.ctx) or self._blocked(month):
            self._say(reason, theme.AMBER)
            return
        if month > f"{date.today():%Y-%m}":
            self._say(f"{diot.month_label(month).capitalize()} todavía no llega.", theme.AMBER)
            return
        book = bank_file(self.ctx, month)
        books = [book] if book and tax_sources.has_bank_ledger(book) else []
        company = next((item.name for item in self.ctx.companies() if item.rfc == rfc), "")
        base, folder = self.ctx.workspace.cfdi_folder, consultation.saved(self.ctx, diot_folder(rfc))
        self._loading = True
        self.run.setEnabled(False)
        self.progress.show()
        self._say("Leyendo XML, DIOT y auxiliares… En Comedores puede tardar alrededor de un minuto.", theme.MUTED)

        def work():
            source = vat_check.prepare(base, rfc, month, book or None, folder, books, company)
            try:
                review = xml_service.review(self.ctx.workspace, rfc, xml_review.RECEIVED, int(month[:4]))
                warning = xml_review.warning(xml_review.of_worksheet(review, source.sheet))
            except Exception as error:  # noqa: BLE001 - la comparación sigue sirviendo sin este aviso
                warning = f"No se pudieron validar los XML del mes: {error}"
            return source, vat_check.differences(source), resico.of_month(source.sheet), warning

        def finish() -> None:
            self._loading = False
            self.run.setEnabled(True)
            self.progress.hide()

        def done(value) -> None:
            finish()
            if (rfc, month) != (self.rfc, self.month_key()):
                self._say("Cambió la empresa o el mes: presione «Validar».", theme.AMBER)
                return
            self.source, self.found, self.resico, self.xml_warning = value
            self._say("Listo.", theme.GREEN)
            self._compare()

        def failed(message: str) -> None:
            finish()
            self._say(f"No se pudo validar: {message}", theme.RED)

        run_in_background(work, done, failed)

    # -- comparar ------------------------------------------------------

    def _compare(self) -> None:
        presented = self._seen = self._presented()
        before = self.mode.currentText() == BEFORE
        self.books_label.setText(bank_text(bank_file(self.ctx, self.month_key())))
        if presented is None:
            self.return_label.setText("Sin declaración cargada en este mes.")
        else:
            day = presented.presented
            self.return_label.setText(f"Declaración cargada: {presented.kind.lower()}, operación {presented.operation}, "
                                      f"presentada el {day[8:10]}/{day[5:7]}/{day[:4]}.")
        self.result = None
        if self.source is not None:
            declared = (vat_check.load_draft(self._folder(), self.month_key()) if before
                        else vat_check.declared_amounts(presented) if presented else {})
            self.result = vat_check.check(self.source, declared, None if before else presented, found=self.found, resico_rows=self.resico,
                                          xml_warning=self.xml_warning)
        self._show(before)

    def _show(self, before: bool) -> None:
        result = self.result
        self.export.setEnabled(result is not None)
        while self.tabs.count() > 2:
            old = self.tabs.widget(2)
            self.tabs.removeTab(2)
            old.deleteLater()
        self.table.blockSignals(True)
        self.table.setHorizontalHeaderItem(AMOUNT, QTableWidgetItem("Por declarar" if before else "Declarado"))
        self.table.setRowCount(len(result.rows) if result else 0)
        for index, row in enumerate(result.rows if result else ()):
            self._show_row(index, row, before)
        self.table.blockSignals(False)
        self.tabs.setTabText(1, f"Qué falta ({len(result.pending)})" if result else "Qué falta")
        if result is None:
            self.summary.setText("Elija mes y año y presione «Validar».")
            self.notes.setText("")
            self.pending.setText("")
            return
        month = diot.month_label(result.month).capitalize()
        if result.ready:
            text, color = ("lista para presentar: todo cuadra." if before else "todo cuadra."), theme.GREEN
        else:
            review = sum(1 for row in result.rows if row.state not in (vat_check.MATCHES, vat_check.TOGETHER))
            text = f"{review} renglón(es) por revisar y {len(result.pending)} aviso(s) en «Qué falta»."
            color = theme.AMBER
        hint = " Escriba en «Por declarar» los importes que va a capturar en el SAT." if before and not self.only_reads else ""
        self.summary.setText(f"<b>{month}</b> · <span style='color:{color}'>{text}</span>{hint}")
        self.notes.setText("\n\n".join(f"• {note}" for note in result.notes) or "Sin diferencias que explicar.")
        self.pending.setText("\n\n".join(f"• {note}" for note in result.pending) or "Nada pendiente.")
        for key, found in result.differences.items():
            self.tabs.addTab(self._differences(found), f"{vat_check.SHEETS[key]} ({len(found)})")
        if result.resico:
            self.tabs.addTab(self._resico(result.resico), f"RESICO por revisar ({len(result.resico)})")

    def _show_row(self, index: int, row: vat_check.Row, before: bool) -> None:
        values = (row.concept, row.declared, row.ledger, row.app, row.against_ledger, row.against_app, row.state)
        for column, value in enumerate(values):
            number = isinstance(value, Decimal)
            item = _item(money(value) if number else str(value or ""), number)
            if column == AMOUNT and before and not self.only_reads and row.key in vat_check.TYPED:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                item.setBackground(QBrush(QColor(theme.AMBER_SOFT)))
                item.setToolTip("Escriba el importe que va a declarar.")
            elif column in (4, 5) and number:
                item.setForeground(QBrush(QColor(theme.GREEN if abs(value) <= taxes.TOLERANCE else theme.RED)))
            elif column == 6:
                color, soft = COLORS[row.state]
                item.setForeground(QBrush(QColor(color)))
                item.setBackground(QBrush(QColor(soft)))
            if row.key == vat_check.NET:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            item.setData(Qt.ItemDataRole.UserRole, row.key)
            self.table.setItem(index, column, item)

    @staticmethod
    def _differences(found: list[taxes.Mismatch]) -> QTableWidget:
        table = _table(MISMATCHES, tuple(range(len(MISMATCHES))))
        for column, width in enumerate((150, 95, 150, 320, 110, 760)):
            table.setColumnWidth(column, width)
        table.setRowCount(len(found))
        for index, one in enumerate(found):
            values = (one.side, f"{one.day:%d/%m/%Y}" if one.day else "", one.reference, one.name, money(one.vat), one.detail)
            for column, text in enumerate(values):
                item = _item(text, column == 4)
                item.setToolTip(text)
                table.setItem(index, column, item)
        return table

    @staticmethod
    def _resico(rows: list[resico.Row]) -> QTableWidget:
        titles = ("Situación", "Proveedor", "Fecha", "Folio", "Base sin IVA", "ISR retenido", "ISR al 1.25%", "Faltó retener", "Detalle")
        table = _table(titles, tuple(range(len(titles))))
        for column, width in enumerate((150, 290, 95, 90, 115, 115, 115, 115, 620)):
            table.setColumnWidth(column, width)
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            cfdi = row.cfdi
            values = (row.state, cfdi.issuer_name, f"{cfdi.issued:%d/%m/%Y}", cfdi.folio or cfdi.uuid[:8], money(row.base),
                      money(row.withheld), money(row.expected), money(row.missing), row.detail)
            for column, text in enumerate(values):
                item = _item(text, 4 <= column <= 7)
                item.setToolTip(text)
                table.setItem(index, column, item)
        return table

    def _typed(self, item: QTableWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        if item.column() != AMOUNT or key not in vat_check.TYPED or self.source is None:
            return
        text = item.text().strip()
        value = tax_sources.amount(text) if text else None
        draft = vat_check.load_draft(self._folder(), self.month_key())
        if text and value is None:
            self._say(f"«{text}» no es un importe.", theme.RED)
        else:
            draft.pop(key, None)
            if value is not None:
                draft[key] = value
            try:
                vat_check.save_draft(self._folder(), self.month_key(), draft)
                self._say("Importe guardado.", theme.GREEN)
            except OSError as error:
                self._say(f"No se pudo guardar el importe: {error}", theme.RED)
        self._compare()

    # -- archivos ------------------------------------------------------

    def _choose_returns(self) -> None:
        key = f"impuestos_carpeta_declaraciones_{self.rfc}"
        config = self.ctx.workspace.read_config()
        start = config.get(key, "") or str(Path.home() / "Documents")
        names, _ = QFileDialog.getOpenFileNames(self, "Declaración presentada", start, "PDF (*.pdf)")
        if names:
            config[key] = str(Path(names[0]).parent)
            self.ctx.workspace.write_config(config)
            self.load_returns(names)

    def load_returns(self, names: list[str]) -> None:
        loaded, problems = store_returns(self.rfc, names)
        if loaded:
            months = sorted({item.month for item in loaded})
            self._say(f"Declaración guardada en: {', '.join(diot.month_label(key) for key in months)}.", theme.GREEN)
            if self.month_key() in months:
                self.mode.blockSignals(True)
                self.mode.setCurrentText(PRESENTED)
                self.mode.blockSignals(False)
            self._compare()
        if problems:
            QMessageBox.warning(self, "Declaraciones que no se cargaron", "\n\n".join(problems))

    def _export(self) -> None:
        if self.result is None or self.source is None:
            return
        kind = "presentada" if self.result.presented else "antes de presentar"
        output = taxes_folder(self.rfc) / self.result.month / f"Validar IVA {self.rfc} {self.result.month} {kind}.xlsx"
        try:
            vat_check.write_excel(self.result, self.source, output)
        except OSError as error:
            self._say(f"No se pudo guardar (¿está abierto el Excel?): {error}", theme.RED)
            return
        self._say(f"Excel guardado: {output.name}", theme.GREEN)
        os.startfile(str(output))  # noqa: S606

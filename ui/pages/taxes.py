"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/taxes.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Impuestos del mes: la cédula para llenar la declaración (IVA, retenciones
    de IVA e ISR e ISR por sueldos) y, ya presentada, su comparativa contra
    los XML. La app no presenta ni modifica declaraciones.
===============================================================================
"""

from __future__ import annotations

import os
from datetime import date
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core import consultation
from core.network_folder import why_not_ready
from reports import diot, tax_return, tax_sources, taxes
from ui import theme
from ui.pages.diot import _item, _table, bank_file, diot_folder, money, month_options
from ui.widgets import Card, PageHeader, run_in_background

LINES = ("Impuesto", "Renglón", "A capturar", "XML", "Visor SAT", "Contabilidad", "Diferencia", "Nota")
CHECKS = ("Impuesto", "Renglón", "Prellenado SAT", "Declarado", "Cédula", "Declarado − cédula", "Contabilidad")
MISMATCHES = ("Dónde está", "Fecha", "Póliza o folio", "Descripción o proveedor", "Efecto", "Detalle")


def taxes_folder(rfc: str) -> Path:
    return diot_folder(rfc).parent.parent / "Impuestos" / rfc


def default_view(rfc: str, month: str) -> str:
    """El visor de nóminas más reciente de Descargas, si el usuario no eligió otro."""

    found = tax_sources.find_payroll_view(Path.home() / "Downloads", rfc, int(month[:4])) if rfc else None
    return str(found) if found else ""


def store_returns(rfc: str, names: list[str]) -> tuple[list[tax_return.TaxReturn], list[str]]:
    """Guarda cada declaración de la empresa en su mes. Devuelve las cargadas y los problemas."""

    loaded, problems = [], []
    for name in names:
        try:
            item = tax_return.read_return(name)
            if item.rfc != rfc:
                raise ValueError(f"es de {item.rfc}, no de {rfc}.")
            tax_return.save_return(item, taxes_folder(item.rfc))
            loaded.append(item)
        except (OSError, ValueError) as error:
            problems.append(f"{Path(name).name}: {error}")
    return loaded, problems


class TaxesPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window
        self.taxes: taxes.Taxes | None = None
        self._loading = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)
        layout.addWidget(PageHeader(
            "Impuestos",
            "Importes para llenar la declaración de IVA, retenciones e ISR por sueldos, por fecha de pago. "
            "Ya presentada, cárguela para validarla contra los XML.",
        ))
        layout.addWidget(self._source_card())
        layout.addWidget(self._work_card(), 1)

    # -- armado --------------------------------------------------------

    def _source_card(self) -> Card:
        card = Card("Mes y archivos", "El IVA acreditable y las retenciones salen de lo aplicado en «DIOT»: valide ahí primero.")
        top = QHBoxLayout()
        top.setSpacing(10)
        self.month = QComboBox()
        for key in month_options(date.today()):
            self.month.addItem(diot.month_label(key).capitalize(), key)
        self.month.setCurrentIndex(1)  # el mes anterior es el que se presenta
        self.calculate = QPushButton("Calcular")
        self.calculate.setObjectName("primary")
        top.addWidget(self.month)
        top.addStretch()
        top.addWidget(self.calculate)
        card.body.addLayout(top)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setColumnStretch(2, 1)
        self.pick_view, self.clear_view, self.view_label = QPushButton("Visor de nóminas…"), QPushButton("Quitar"), QLabel("")
        self.pick_view.setToolTip("Excel DetalleMensual que se descarga del visor de nóminas del SAT.")
        self.pick_books, self.clear_books, self.books_label = QPushButton("Auxiliares…"), QPushButton("Quitar"), QLabel("")
        self.pick_books.setToolTip(
            "Excel de «Mayores y auxiliares» de Microsip. Puede elegir varios: IVA acreditable pagado, IVA trasladado "
            "cobrado, retenciones y sueldos."
        )
        self.pick_return, self.clear_return, self.return_label = (
            QPushButton("Declaración presentada…"), QPushButton("Quitar"), QLabel(""))
        self.pick_return.setToolTip("PDF de la declaración, no el acuse. Puede elegir varios, también de otros meses.")
        for row, widgets in enumerate((
            (self.pick_view, self.clear_view, self.view_label),
            (self.pick_books, self.clear_books, self.books_label),
            (self.pick_return, self.clear_return, self.return_label),
        )):
            widgets[2].setObjectName("muted")
            widgets[2].setWordWrap(True)
            for column, widget in enumerate(widgets):
                grid.addWidget(widget, row, column)
        card.body.addLayout(grid)

        self.month.currentIndexChanged.connect(lambda _: self._forget())
        self.calculate.clicked.connect(self._calculate)
        self.pick_view.clicked.connect(self._choose_view)
        self.clear_view.clicked.connect(lambda: self._remember("visor_nominas", None))
        self.pick_books.clicked.connect(self._choose_books)
        self.clear_books.clicked.connect(lambda: self._remember("auxiliares", None))
        self.pick_return.clicked.connect(self._choose_returns)
        self.clear_return.clicked.connect(self._remove_returns)
        self.pick_return.setVisible(not consultation.only_reads(self.ctx))
        return card

    def _work_card(self) -> Card:
        card = Card("Para la declaración", "Capture la columna «A capturar». Contabilidad y visor son para comprobar.")
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        card.body.addWidget(self.summary)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        card.body.addWidget(self.progress)

        self.lines = self._sized(LINES, (205, 335, 100, 115, 105, 115, 100, 480))
        self.checks = self._sized(CHECKS, (205, 420, 120, 110, 110, 150, 120))
        self.mismatches = self._sized(MISMATCHES, (150, 95, 160, 340, 95, 760))
        self.notes, self.warnings = QLabel(""), QLabel("")
        for label in (self.notes, self.warnings):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.warnings.setContentsMargins(12, 12, 12, 12)
        compared = QWidget()
        body = QVBoxLayout(compared)
        body.setContentsMargins(0, 10, 0, 0)
        body.addWidget(self.notes)
        body.addWidget(self.checks, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.lines, "Cédula")
        self.tabs.addTab(compared, "Contra lo presentado")
        self.tabs.addTab(self.mismatches, "Acreditable que difiere")
        self.tabs.addTab(self.warnings, "Avisos")
        self.tabs.setMinimumHeight(520)
        card.body.addWidget(self.tabs, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.open_folder = QPushButton("Abrir carpeta")
        self.export = QPushButton("Exportar Excel")
        self.open_folder.clicked.connect(self._open_folder)
        self.export.clicked.connect(self._export)
        actions.addWidget(self.status, 1)
        actions.addWidget(self.open_folder)
        actions.addWidget(self.export)
        card.body.addLayout(actions)
        return card

    @staticmethod
    def _sized(columns: tuple[str, ...], widths: tuple[int, ...]) -> QTableWidget:
        table = _table(columns, tuple(range(len(columns))))
        for column, width in enumerate(widths):
            table.setColumnWidth(column, width)
        return table

    # -- estado --------------------------------------------------------

    def refresh(self) -> None:
        if self.taxes is not None and self.taxes.rfc != self.ctx.rfc:
            self.taxes = None
            self._say("", theme.MUTED)
        self._show()

    def _month_key(self) -> str:
        return self.month.currentData()

    def _saved(self, name: str, default):
        return self.ctx.workspace.read_config().get(f"impuestos_{name}_{self.ctx.rfc}", default) if self.ctx.rfc else default

    def _save(self, name: str, value) -> None:
        config = self.ctx.workspace.read_config()
        key = f"impuestos_{name}_{self.ctx.rfc}"
        if value:
            config[key] = value
        else:
            config.pop(key, None)
        self.ctx.workspace.write_config(config)

    def _remember(self, name: str, value) -> None:
        if self.ctx.rfc:
            self._save(name, value)
            self._forget()

    def _forget(self) -> None:
        self.taxes = None
        self._say("", theme.MUTED)
        self._show()

    def _view_file(self) -> str:
        return self._saved("visor_nominas", "") or default_view(self.ctx.rfc, self._month_key())

    def _returns(self) -> list[tax_return.TaxReturn]:
        return tax_return.load_returns(consultation.saved(self.ctx, taxes_folder(self.ctx.rfc)), self._month_key()) if self.ctx.rfc else []

    def _show(self) -> None:
        ready = bool(self.ctx.rfc)
        for button in (self.pick_view, self.pick_books, self.pick_return, self.calculate):
            button.setEnabled(ready and not self._loading)
        view, books, returns = self._view_file(), self._saved("auxiliares", []), self._returns()
        chosen = bool(self._saved("visor_nominas", ""))
        self.clear_view.setVisible(chosen)
        if view and Path(view).exists():
            day = date.fromtimestamp(Path(view).stat().st_mtime)
            self.view_label.setText(f"{Path(view).name}, descargado el {day:%d/%m/%Y}" + ("" if chosen else " (encontrado en Descargas)"))
        else:
            self.view_label.setText(f"No se encontró: {view}" if view else "Sin visor: el ISR por sueldos sale solo de los XML.")
        self.clear_books.setVisible(bool(books))
        self.books_label.setText(", ".join(Path(name).name for name in books) or "Sin auxiliares: no se compara contra contabilidad.")
        self.clear_return.setVisible(bool(returns) and not consultation.only_reads(self.ctx))
        self.return_label.setText(" · ".join(
            f"{item.file} ({item.kind.lower()}, {item.presented[8:10]}/{item.presented[5:7]}/{item.presented[:4]})" for item in returns
        ) or "Sin declaración cargada en este mes.")
        self.export.setEnabled(self.taxes is not None)
        self._show_taxes(returns)

    def _show_taxes(self, returns: list[tax_return.TaxReturn]) -> None:
        result = self.taxes
        presented = tax_return.merged(returns)
        for table in (self.lines, self.checks, self.mismatches):
            table.setRowCount(0)
        self.tabs.setTabText(3, f"Avisos ({len(result.warnings)})" if result else "Avisos")
        if result is None:
            self.summary.setText("Elija el mes y presione «Calcular»." if self.ctx.rfc else "Agregue una empresa.")
            self.notes.setText("")
            self.warnings.setText("")
            return
        favor = result.amount("iva_a_favor")
        vat = f"IVA a favor <b>${favor:,.0f}</b>" if favor else f"IVA a cargo <b>${result.amount('iva_a_cargo'):,.0f}</b>"
        text = (f"<b>{diot.month_label(result.month).capitalize()}</b> · {vat} · IVA retenido <b>${result.amount('iva_retenido'):,.0f}</b> · "
                f"ISR retenido <b>${result.amount('isr_retenido'):,.0f}</b> · ISR sueldos <b>${result.amount('isr_sueldos'):,.0f}</b>")
        if result.sheet.pending:
            text += f" · <span style='color:{theme.AMBER}'>{len(result.sheet.pending)} por validar en la DIOT</span>"
        self.summary.setText(text)

        self._fill(self.lines, [
            (line.section, line.concept, line.amount, line.xml, line.view, line.ledger, line.difference, line.note) for line in result.lines
        ], {index for index, line in enumerate(result.lines) if line.total}, pesos=(2,), marks=(6,),
            whole={index for index, line in enumerate(result.lines) if line.key == "trabajadores"})
        self._fill(self.mismatches, [
            (item.side, item.day, item.reference, item.name, item.vat, item.detail) for item in result.mismatches
        ], set())
        self.warnings.setText("\n\n".join(f"• {text}" for text in result.warnings) or "Sin avisos.")
        if presented is None:
            self.notes.setText("Cargue el PDF de la declaración presentada para compararla.")
            return
        checks, notes = taxes.compare(result, presented)
        self.notes.setText("\n".join(f"• {text}" for text in notes))
        self._fill(self.checks, [
            (check.section, check.concept, check.sat, check.declared, check.app, check.difference, check.ledger) for check in checks
        ], {index for index, check in enumerate(checks) if check.total}, pesos=(2, 3, 4, 5), marks=(5,))

    @staticmethod
    def _fill(table: QTableWidget, rows: list[tuple], bold: set[int], pesos=(), marks=(), whole=frozenset()) -> None:
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, value in enumerate(row):
                if isinstance(value, Decimal):
                    text = f"{value:,.0f}" if column in pesos or index in whole else money(value)
                else:
                    text = f"{value:%d/%m/%Y}" if isinstance(value, date) else str(value or "")
                item = _item(text, isinstance(value, Decimal))
                item.setToolTip(text)
                if index in bold:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                if column in marks and isinstance(value, Decimal):
                    item.setForeground(QBrush(QColor(theme.GREEN if abs(value) <= taxes.TOLERANCE else theme.RED)))
                table.setItem(index, column, item)

    # -- archivos ------------------------------------------------------

    def _choose_view(self) -> None:
        current = self._view_file()
        start = str(Path(current).parent) if current else str(Path.home() / "Downloads")
        name, _ = QFileDialog.getOpenFileName(self, "Visor de nóminas", start, "Excel (*.xlsx)")
        if name:
            self._remember("visor_nominas", name)

    def _choose_books(self) -> None:
        current = self._saved("auxiliares", [])
        start = str(Path(current[0]).parent) if current else str(Path.home() / "Documents")
        names, _ = QFileDialog.getOpenFileNames(self, "Auxiliares de Microsip", start, "Excel (*.xlsx *.xls)")
        if names:
            self._remember("auxiliares", names)

    def _choose_returns(self) -> None:
        start = self._saved("carpeta_declaraciones", "") or str(Path.home() / "Documents")
        names, _ = QFileDialog.getOpenFileNames(self, "Declaración presentada", start, "PDF (*.pdf)")
        if names:
            self.load_returns(names)

    def load_returns(self, names: list[str]) -> None:
        """Guarda cada declaración en su mes; las que no sirven se avisan."""

        loaded, problems = store_returns(self.ctx.rfc, names)
        if loaded:
            self._save("carpeta_declaraciones", str(Path(names[0]).parent))
            months = ", ".join(diot.month_label(key) for key in sorted({item.month for item in loaded}))
            self._say(f"Declaración guardada en: {months}.", theme.GREEN)
        self._show()
        if loaded and self.taxes is not None:
            self.tabs.setCurrentIndex(1)
        if problems:
            QMessageBox.warning(self, "Declaraciones que no se cargaron", "\n\n".join(problems))

    def _remove_returns(self) -> None:
        month = self._month_key()
        answer = QMessageBox.question(
            self, "Quitar declaración",
            f"¿Quitar de la app la declaración de {diot.month_label(month)}? Su PDF no se borra.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            tax_return.remove_returns(taxes_folder(self.ctx.rfc), month)
            self._show()

    # -- calcular ------------------------------------------------------

    def _calculate(self) -> None:
        rfc, month = self.ctx.rfc, self._month_key()
        if not rfc or self._loading:
            return
        if problem := why_not_ready(self.ctx):
            self._say(problem, theme.AMBER)
            return
        payments_file = bank_file(self.ctx, month)
        base, view, books = self.ctx.workspace.cfdi_folder, self._view_file(), self._saved("auxiliares", [])
        decisions = consultation.saved(self.ctx, diot_folder(rfc))
        self._loading = True
        self.calculate.setEnabled(False)
        self.progress.show()
        self._say("Leyendo XML, pagos, visor y auxiliares…", theme.MUTED)

        def finish() -> None:
            self._loading = False
            self.progress.hide()

        def done(result: taxes.Taxes) -> None:
            finish()
            if (rfc, month) == (self.ctx.rfc, self._month_key()):
                self.taxes = result
                self._say(f"{len(result.warnings)} aviso(s) por revisar." if result.warnings else "Listo.",
                          theme.AMBER if result.warnings else theme.GREEN)
            else:
                self._say("", theme.MUTED)
            self._show()

        def failed(message: str) -> None:
            finish()
            self._show()
            self._say(f"No se pudo calcular: {message}", theme.RED)

        run_in_background(
            lambda: taxes.prepare(base, rfc, month, payments_file or None, decisions, view or None, books), done, failed)

    def _export(self) -> None:
        result, presented = self.taxes, tax_return.merged(self._returns())
        output = taxes_folder(result.rfc) / result.month / f"Impuestos {result.rfc} {result.month}.xlsx"
        self.export.setEnabled(False)

        def done(path: Path) -> None:
            self.export.setEnabled(self.taxes is not None)
            self._say(f"Excel guardado: {path.name}", theme.GREEN)
            os.startfile(str(path))  # noqa: S606

        def failed(message: str) -> None:
            self.export.setEnabled(self.taxes is not None)
            self._say(f"No se pudo exportar (¿está abierto el Excel?): {message}", theme.RED)

        run_in_background(lambda: taxes.write_excel(result, output, presented), done, failed)

    def _open_folder(self) -> None:
        if not self.ctx.rfc:
            return
        folder = taxes_folder(self.ctx.rfc) / self._month_key()
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        os.startfile(str(folder))  # noqa: S606

    def _say(self, text: str, color: str) -> None:
        self.status.setStyleSheet(f"color: {color};")
        self.status.setText(text)

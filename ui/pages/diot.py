"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/diot.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    DIOT por mes en dos pasos:

    1. Validar: la tabla muestra cada factura, pago y nota de crédito con su
       propuesta. Lo que la app no puede decidir queda «Por validar» hasta
       que el usuario marque Sí o No (con su antecedente) y presione Aplicar.
    2. Generar DIOT: solo si no queda nada por validar ni cambios sin
       aplicar. Muestra una vista previa y al confirmar crea el .txt de la
       carga batch y el Excel del papel de trabajo.

    «Comparativa» muestra lo aplicado contra el visor de CFDI del SAT.
===============================================================================
"""

from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core import xml_service
from reports import bank_book, diot, diot_visor, xml_review
from ui import theme
from ui.widgets import Card, PageHeader, run_in_background

COLUMNS = ("¿Entra?", "Categoría", "Proveedor", "RFC", "Fecha", "Pago", "%", "Valor", "IVA",
           "Motivo", "Antecedente")
ENTERS, CATEGORY, SUPPLIER, RFC, ISSUED, PAID, SHARE, VALUE, VAT, REASON, NOTE = range(len(COLUMNS))
FILTERS = {
    "Todas": lambda entry: True,
    "Por validar": lambda entry: entry.enters is None,
    "Entran": lambda entry: entry.enters is True,
    "No entran": lambda entry: entry.enters is False,
}
METHODS = {
    "PUE y PPD": None,
    "Solo PUE": (diot.PUE,),
    "Solo PPD": (diot.PPD, diot.NO_COMPLEMENT),
    "Notas de crédito": (diot.CREDIT,),
}
STATE = {
    True: ("Sí", theme.GREEN, theme.GREEN_SOFT),
    False: ("No", theme.MUTED, theme.SLATE_SOFT),
    None: ("Por validar", theme.AMBER, theme.AMBER_SOFT),
}
FOLLOW_COLUMNS = ("Estado", "Proveedor", "Folio factura", "Declarada en", "Antecedente")


def diot_folder(rfc: str) -> Path:
    documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    return Path(documents or Path.home()) / "SATDownloaderPro" / "DIOT" / rfc


def bank_file(ctx, month: str) -> str:
    """El Excel de Bancos de la empresa para ese mes, o vacío si no está en su carpeta."""

    documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    company = next((item.name for item in ctx.companies() if item.rfc == ctx.rfc), "")
    found = bank_book.find(Path(documents or Path.home()) / "EMPRESAS", company, int(month[:4]))
    return str(found) if found else ""


def bank_text(path: str) -> str:
    """Nombre del Excel de Bancos y cuándo se guardó, para saber si ya trae lo último."""

    if not path:
        return "No se encontró el Excel de Bancos en la carpeta de la empresa: se usan solo los XML."
    saved = datetime.fromtimestamp(Path(path).stat().st_mtime)
    return f"Pagos y auxiliares de {Path(path).name}, guardado el {saved:%d/%m/%Y %H:%M}."


def month_options(today: date, count: int = 24) -> list[str]:
    """Meses para elegir, del más reciente (el mes en curso) hacia atrás."""

    keys, year, month = [], today.year, today.month
    for _ in range(count):
        keys.append(f"{year:04d}-{month:02d}")
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return keys


def visible_entries(entries: list[diot.Entry], state: str, method: str, touched: set[str]) -> list[diot.Entry]:
    """Filas a mostrar. En «Por validar» siguen las ya marcadas hasta que se apliquen."""

    kinds = METHODS[method]
    return [
        entry for entry in entries
        if (kinds is None or entry.kind in kinds)
        and (FILTERS[state](entry) or (state == "Por validar" and entry.key in touched))
    ]


def money(value: Decimal) -> str:
    return f"{value:,.2f}"


def _item(text: str, right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
    if right:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return item


def _table(columns, stretch: tuple[int, ...]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setWordWrap(False)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(34)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    for column in stretch:
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        table.setColumnWidth(column, 220)
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return table


class PreviewDialog(QDialog):
    """Vista previa de la DIOT antes de crear el archivo de texto."""

    COLUMNS = ("Proveedor", "RFC", "Operación", "Valor 16%", "Devoluciones 16%", "IVA 16%", "Valor 8%",
               "IVA 8%", "Tasa 0%", "Exento", "No objeto", "IVA retenido")
    FIELDS = (12, 13, 22, 8, 18, 51, 50, 52, 48)

    def __init__(self, sheet: diot.Worksheet, rows: list[diot.DiotRow], warnings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Vista previa · DIOT de {diot.month_label(sheet.month)}")
        self.resize(1180, 680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        title = QLabel(f"DIOT de {diot.month_label(sheet.month)} · {sheet.rfc}")
        title.setObjectName("cardTitle")
        layout.addWidget(title)
        vat = sum((entry.vat for entry in sheet.included), Decimal("0"))
        text = (f"{len(rows)} proveedores/renglones con {len(sheet.included)} facturas, pagos y notas de crédito. "
                f"IVA acreditable: ${money(vat)}.")
        if sheet.cedula_vat is not None:
            text += f" En la cédula: ${money(sheet.cedula_vat)}."
        text += " Revise los importes; al aceptar se crea el archivo de texto para la carga batch."
        hint = QLabel(text)
        hint.setWordWrap(True)
        hint.setObjectName("cardHint")
        layout.addWidget(hint)
        if warnings:
            note = QLabel("Avisos: " + " · ".join(f"{name}: {warning}" for name, warning in warnings[:6]))
            note.setWordWrap(True)
            note.setStyleSheet(f"color: {theme.AMBER};")
            layout.addWidget(note)

        table = _table(self.COLUMNS, (0,))
        table.setRowCount(len(rows) + 1)
        totals = [0] * len(self.FIELDS)
        for index, row in enumerate(rows):
            table.setItem(index, 0, _item(row.name))
            table.setItem(index, 1, _item(row.rfc))
            table.setItem(index, 2, _item(diot.OPERATION.get(row.fields[1], row.fields[1])))
            for column, number in enumerate(self.FIELDS):
                value = int(row.fields[number - 1] or 0)
                totals[column] += value
                table.setItem(index, column + 3, _item(f"{value:,}" if value else "", True))
        last = len(rows)
        for column, text in enumerate(("TOTAL", "", "", *[f"{value:,}" for value in totals])):
            item = _item(text, column >= 3)
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            table.setItem(last, column, item)
        table.setColumnWidth(0, 280)
        layout.addWidget(table, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()
        back = QPushButton("Regresar a validar")
        back.clicked.connect(self.reject)
        accept = QPushButton("Aceptar y generar archivo")
        accept.setObjectName("primary")
        accept.setDefault(True)
        accept.clicked.connect(self.accept)
        buttons.addWidget(back)
        buttons.addWidget(accept)
        layout.addLayout(buttons)


class ComparisonDialog(QDialog):
    """La DIOT del mes contra el visor del SAT, con la explicación de la diferencia."""

    def __init__(self, comparison: diot_visor.Comparison, pending: int, save, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Comparativa contra el visor · {diot.month_label(comparison.month)}")
        self.resize(1240, 760)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        title = QLabel(f"DIOT contra visor · {diot.month_label(comparison.month)} · {comparison.rfc}")
        title.setObjectName("cardTitle")
        layout.addWidget(title)
        hint = QLabel(
            f"Visor: hoja «{comparison.visor_sheet}» de {comparison.visor_file}. El visor suma las PUE por fecha de "
            "factura y los complementos por fecha de pago; la DIOT lleva lo pagado en el mes."
        )
        hint.setWordWrap(True)
        hint.setObjectName("cardHint")
        layout.addWidget(hint)
        if pending:
            note = QLabel(f"Faltan {pending} por validar: la columna DIOT todavía no las incluye.")
            note.setStyleSheet(f"color: {theme.AMBER};")
            layout.addWidget(note)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._lines(comparison), "Comparativa")
        self.tabs.addTab(self._bridge(comparison), "Del visor a la DIOT")
        self.tabs.addTab(self._differences(comparison), f"Facturas que difieren ({len(comparison.differences)})")
        layout.addWidget(self.tabs, 1)

        buttons = QHBoxLayout()
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.export = QPushButton("Exportar Excel")
        self.export.clicked.connect(lambda: save(self))
        close = QPushButton("Cerrar")
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        buttons.addWidget(self.status, 1)
        buttons.addWidget(self.export)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    @staticmethod
    def _fill(table: QTableWidget, rows: list[tuple], bold: set[int], differences: tuple[int, ...] = ()) -> QTableWidget:
        table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, value in enumerate(row):
                if isinstance(value, Decimal):
                    text = money(value)
                elif isinstance(value, date):
                    text = f"{value:%d/%m/%Y}"
                else:
                    text = "" if value is None else str(value)
                item = _item(text, isinstance(value, (Decimal, int)))
                item.setToolTip(text)
                if index in bold:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                if column in differences and isinstance(value, (Decimal, int)):
                    close = abs(value) <= diot_visor.TOLERANCE if isinstance(value, Decimal) else value == 0
                    item.setForeground(QBrush(QColor(theme.GREEN if close else theme.RED)))
                table.setItem(index, column, item)
        return table

    def _lines(self, comparison: diot_visor.Comparison) -> QTableWidget:
        table = _table(("Grupo", "Concepto", "Visor", "XML descargados", "XML − Visor", "DIOT", "DIOT − Visor"), (0,))
        rows, bold = [], set()
        for index, line in enumerate(comparison.lines):
            if line.diot is None:  # número de CFDI
                rows.append((line.group, line.concept, int(line.visor), int(line.xml), int(line.xml - line.visor), "", ""))
            else:
                rows.append((line.group, line.concept, line.visor, line.xml, line.xml - line.visor, line.diot, line.diot - line.visor))
            if line.group == "Total":
                bold.add(index)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        return self._fill(table, rows, bold, (4, 6))

    def _bridge(self, comparison: diot_visor.Comparison) -> QTableWidget:
        table = _table(("Concepto", "Facturas", "Valor sin IVA", "IVA"), (0,))
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        bold = {index for index, row in enumerate(comparison.bridge) if row[0].startswith(diot_visor.TOTAL_ROWS)}
        return self._fill(table, comparison.bridge, bold)

    def _differences(self, comparison: diot_visor.Comparison) -> QTableWidget:
        table = _table(("Causa", "Proveedor", "RFC", "Fecha", "Pago", "Valor sin IVA", "IVA", "Motivo y antecedente",
                        "Folio factura"), (0, 1, 7))
        table.setColumnWidth(0, 330)
        rows = [(item.cause, item.supplier, item.rfc, item.issued, item.paid, item.value, item.vat, item.detail, item.invoice)
                for item in comparison.differences]
        return self._fill(table, rows, set())


class DiotPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window
        self.sheet: diot.Worksheet | None = None
        self._loading = ""
        self._dirty = False
        self._touched: set[str] = set()
        """Filas marcadas desde el último «Aplicar»."""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)
        layout.addWidget(PageHeader(
            "DIOT",
            "Valide qué facturas recibidas entran en el mes, aplique y genere el archivo de la carga "
            "batch. Se guarda en Documentos\\SATDownloaderPro\\DIOT.",
        ))
        layout.addWidget(self._source_card())
        layout.addWidget(self._work_card(), 1)
        layout.addWidget(self._follow_card())

    # -- armado --------------------------------------------------------

    def _source_card(self) -> Card:
        card = Card("Mes")
        row = QHBoxLayout()
        row.setSpacing(10)
        self.month = QComboBox()
        today = date.today()
        for key in month_options(today):
            self.month.addItem(diot.month_label(key).capitalize(), key)
        self.month.setCurrentIndex(1)  # el mes anterior es el que se presenta
        self.file = QLabel("")
        self.file.setObjectName("muted")
        self.file.setWordWrap(True)
        self.check_vat = QPushButton("Validar IVA")
        self.check_vat.setToolTip("IVA trasladado, acreditable y retenciones: lo declarado contra contabilidad, XML y DIOT.")
        self.preview_vat = QPushButton("Previo de IVA")
        self.preview_vat.setToolTip("Cuánto IVA se pagaría a una fecha, con lo que ya está en el banco aunque no tenga póliza.")
        self.load = QPushButton("Cargar facturas")
        self.load.setObjectName("primary")
        row.addWidget(self.month)
        row.addWidget(self.file, 1)
        row.addWidget(self.preview_vat)
        row.addWidget(self.check_vat)
        row.addWidget(self.load)
        card.body.addLayout(row)
        self._month_index = self.month.currentIndex()
        self.month.currentIndexChanged.connect(self._month_changed)
        self.preview_vat.clicked.connect(self._preview_vat)
        self.check_vat.clicked.connect(self._check_vat)
        self.load.clicked.connect(self._load)
        return card

    def _work_card(self) -> Card:
        card = Card(
            "Facturas del mes",
            "Las filas «Por validar» necesitan su decisión: seleccione una o varias, escriba el "
            "antecedente si quiere y presione «Sí entra» o «No entra». Después, «Aplicar».",
        )
        self.summary = QLabel("Elija el mes y presione «Cargar facturas».")
        self.summary.setWordWrap(True)
        card.body.addWidget(self.summary)
        self.xml_warning = QLabel("")
        self.xml_warning.setWordWrap(True)
        self.xml_warning.setStyleSheet(f"color: {theme.RED};")
        self.xml_warning.hide()
        card.body.addWidget(self.xml_warning)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        card.body.addWidget(self.progress)

        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.filter = QComboBox()
        self.filter.addItems(FILTERS)
        self.filter.currentIndexChanged.connect(lambda _: self._show_rows())
        self.method = QComboBox()
        self.method.addItems(METHODS)
        self.method.currentIndexChanged.connect(lambda _: self._show_rows())
        self.select_all = QPushButton("Seleccionar todas")
        self.select_all.setToolTip("Selecciona las filas que se ven con los filtros elegidos.")
        self.select_all.clicked.connect(self._select_all)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Antecedente para las seleccionadas (por ejemplo: complemento solicitado el 17/12)")
        self.yes = QPushButton("Sí entra")
        self.no = QPushButton("No entra")
        self.yes.clicked.connect(lambda: self._decide(True))
        self.no.clicked.connect(lambda: self._decide(False))
        tools.addWidget(self.yes)  # sobre la columna ¿Entra?
        tools.addWidget(self.no)
        tools.addWidget(self.filter)
        tools.addWidget(self.method)
        tools.addWidget(self.select_all)
        tools.addWidget(self.note, 1)
        card.body.addLayout(tools)

        self.table = _table(COLUMNS, (CATEGORY, SUPPLIER, REASON, NOTE))
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setMinimumHeight(380)
        self.table.setColumnWidth(CATEGORY, 185)
        self.table.setColumnWidth(SUPPLIER, 190)
        self.table.setColumnWidth(REASON, 240)
        self.table.setColumnWidth(NOTE, 240)
        self.table.horizontalHeader().moveSection(NOTE, CATEGORY)  # el antecedente, junto a ¿Entra?
        self.table.itemChanged.connect(self._note_edited)
        card.body.addWidget(self.table, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.open_folder = QPushButton("Abrir carpeta")
        self.export = QPushButton("Exportar Excel")
        self.export.setToolTip("Papel de trabajo del mes, para revisar fuera de la app.")
        self.apply = QPushButton("Aplicar")
        self.compare = QPushButton("Comparativa")
        self.compare.setToolTip("Lo aplicado contra los datos del visor de CFDI del SAT.")
        self.generate = QPushButton("Generar DIOT")
        self.generate.setObjectName("primary")
        self.open_folder.clicked.connect(self._open_folder)
        self.export.clicked.connect(self._export)
        self.apply.clicked.connect(self._apply)
        self.compare.clicked.connect(lambda: self._compare())
        self.generate.clicked.connect(self._generate)
        actions.addWidget(self.status, 1)
        for button in (self.open_folder, self.export, self.apply, self.compare, self.generate):
            actions.addWidget(button)
        card.body.addLayout(actions)
        return card

    def _follow_card(self) -> Card:
        self.follow_card = Card(
            "Seguimiento de complementos de pago",
            "Facturas PPD que se declararon pagadas sin su complemento. Al cargar las facturas, la app "
            "revisa si el proveedor ya lo emitió.",
        )
        self.follow = _table(FOLLOW_COLUMNS, (0, 1, 4))
        self.follow.setColumnWidth(0, 420)
        self.follow.setMinimumHeight(160)
        self.follow_card.body.addWidget(self.follow)
        self.follow_card.hide()
        return self.follow_card

    # -- estado --------------------------------------------------------

    def refresh(self) -> None:
        self._show_file()
        if self.sheet is not None and self.sheet.rfc == self.ctx.rfc:
            return  # conservar la selección y lo que se esté escribiendo
        self.sheet, self._dirty = None, False
        self._show_rows()

    def _month_key(self) -> str:
        return self.month.currentData()

    def _file_path(self) -> str:
        return bank_file(self.ctx, self._month_key()) if self.ctx.rfc else ""

    def _show_file(self) -> None:
        path = self._file_path()
        self.file.setText(bank_text(path) if self.ctx.rfc else "")
        self.file.setToolTip(path)

    def _may_discard(self) -> bool:
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self, "Cambios sin aplicar", "Hay decisiones sin aplicar. ¿Continuar y descartarlas?",
        )
        return answer == QMessageBox.StandardButton.Yes

    def _month_changed(self, index: int) -> None:
        if index == self._month_index:
            return
        if not self._may_discard():
            self.month.setCurrentIndex(self._month_index)
            return
        self._month_index = index
        self._show_file()
        self._say("", theme.MUTED)
        self._forget()

    def _forget(self) -> None:
        """Otro mes u otro archivo: hay que volver a cargar."""

        self.sheet, self._dirty = None, False
        self.xml_warning.hide()
        self._show_rows()

    # -- cargar --------------------------------------------------------

    def _load(self) -> None:
        rfc, month = self.ctx.rfc, self._month_key()
        base = self.ctx.workspace.cfdi_folder
        payments_file = self._file_path()
        if not rfc or self._loading or not self._may_discard():
            return
        if payments_file and not Path(payments_file).exists():
            self._say(f"No se encontró el Excel de Bancos: {payments_file}", theme.RED)
            return
        token = self._loading = f"{rfc} {month}"
        self.load.setEnabled(False)
        self.progress.show()
        self._say("Leyendo XML" + (" y pagos…" if payments_file else "…"), theme.MUTED)
        folder = diot_folder(rfc)

        def done(sheet: diot.Worksheet) -> None:
            self._loading = ""
            self.load.setEnabled(True)
            self.progress.hide()
            if token != f"{self.ctx.rfc} {self._month_key()}":
                self._say("", theme.MUTED)
                return
            self.sheet, self._dirty = sheet, False
            self.filter.setCurrentText("Por validar" if sheet.pending else "Todas")
            self._show_rows()
            self._warn_xml(sheet)
            self.status.setToolTip("\n".join(sheet.duplicates))
            if sheet.duplicates:
                self._say(
                    f"{len(sheet.duplicates)} aviso(s) de posibles facturas duplicadas entre proveedores. "
                    "Revíselos en «Reportes» antes de aplicar.", theme.RED)
            elif sheet.review:
                self._say(f"{len(sheet.review)} aviso(s) para revisar; están en el Excel exportado.", theme.AMBER)
            else:
                self._say("", theme.MUTED)

        def failed(message: str) -> None:
            self._loading = ""
            self.load.setEnabled(True)
            self.progress.hide()
            self._say(f"No se pudo cargar: {message}", theme.RED)

        run_in_background(lambda: diot.prepare(base, rfc, month, payments_file or None, folder), done, failed)

    def _warn_xml(self, sheet: diot.Worksheet) -> None:
        """Avisa qué XML del mes están por corregir; no cambia si entran o no."""

        self.xml_warning.hide()
        workspace = self.ctx.workspace

        def work() -> str:
            review = xml_service.review(workspace, sheet.rfc, xml_review.RECEIVED, int(sheet.month[:4]))
            return xml_review.warning(xml_review.of_worksheet(review, sheet))

        def show(text: str) -> None:
            if self.sheet is sheet:  # si ya se cargó otro mes, no aplica
                self.xml_warning.setText(text)
                self.xml_warning.setVisible(bool(text))

        run_in_background(work, show, lambda message: show(f"No se pudieron validar los XML del mes: {message}"))

    # -- tabla ---------------------------------------------------------

    def _show_rows(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        sheet = self.sheet
        if sheet is None or not self._dirty:
            self._touched.clear()
        entries = visible_entries(
            sheet.entries, self.filter.currentText(), self.method.currentText(), self._touched
        ) if sheet else []
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            state = _item("")
            self._paint_state(state, entry.enters)
            state.setData(Qt.ItemDataRole.UserRole, entry.key)
            values = {
                CATEGORY: entry.category, SUPPLIER: entry.cfdi.issuer_name, RFC: entry.cfdi.issuer,
                ISSUED: f"{entry.cfdi.issued:%d/%m/%Y}" if entry.cfdi.issued else "",
                PAID: f"{entry.paid:%d/%m/%Y}" if entry.paid else "",
                SHARE: f"{entry.share:.0%}", REASON: entry.reason,
            }
            self.table.setItem(row, ENTERS, state)
            for column, value in values.items():
                item = _item(value, column == SHARE)
                item.setToolTip(value)
                self.table.setItem(row, column, item)
            self.table.setItem(row, VALUE, _item(money(entry.value), True))
            self.table.setItem(row, VAT, _item(money(entry.vat), True))
            note = QTableWidgetItem(entry.note)
            note.setToolTip("Doble clic para escribir el antecedente.")
            self.table.setItem(row, NOTE, note)
        self.table.blockSignals(False)
        self._show_summary()
        self._show_follow()

    @staticmethod
    def _paint_state(item: QTableWidgetItem, enters: bool | None) -> None:
        text, color, soft = STATE[enters]
        item.setText(text)
        item.setForeground(QBrush(QColor(color)))
        item.setBackground(QBrush(QColor(soft)))

    def _select_all(self) -> None:
        self.table.selectAll()
        self.table.setFocus()

    def _show_summary(self) -> None:
        sheet = self.sheet
        ready = sheet is not None
        for widget in (self.filter, self.method, self.select_all, self.note, self.yes, self.no, self.export, self.apply,
                       self.compare, self.generate):
            widget.setEnabled(ready)
        if not ready:
            self.summary.setText("Elija el mes y presione «Cargar facturas»." if self.ctx.rfc else "Agregue una empresa.")
            return
        vat = sum((entry.vat for entry in sheet.included), Decimal("0"))
        excluded = sum(1 for entry in sheet.entries if entry.enters is False)
        text = (f"<b>{diot.month_label(sheet.month).capitalize()}</b> · {sheet.source} · "
                f"Entran <b>{len(sheet.included)}</b> (IVA ${money(vat)}) · No entran <b>{excluded}</b> · "
                f"Por validar <b>{len(sheet.pending)}</b>")
        if sheet.cedula_vat is not None:
            text += f" · IVA en la cédula ${money(sheet.cedula_vat)}"
        if not sheet.metadata_rows:
            text += " · <span style='color:%s'>sin metadata: no se quitaron cancelados</span>" % theme.AMBER
        if self._dirty:
            text += f" · <span style='color:{theme.AMBER}'>cambios sin aplicar</span>"
        self.summary.setText(text)
        self.apply.setObjectName("primary" if self._dirty else "")
        self.apply.style().unpolish(self.apply)
        self.apply.style().polish(self.apply)
        self.generate.setToolTip(self._blocked() or "Ver la vista previa y crear el archivo de texto.")

    def _show_follow(self) -> None:
        rows = self.sheet.follow_up if self.sheet else []
        self.follow_card.setVisible(bool(rows))
        self.follow.setRowCount(len(rows))
        for index, row in enumerate(rows):
            state = _item(row["estado"])
            state.setForeground(QBrush(QColor(theme.GREEN if row["recibido"] else theme.AMBER)))
            self.follow.setItem(index, 0, state)
            for column, value in enumerate((row["proveedor"], row["folio"], diot.month_label(row["mes"]), row["antecedente"]), start=1):
                self.follow.setItem(index, column, _item(value))

    def _selected(self) -> list[diot.Entry]:
        keys = {self.table.item(index.row(), ENTERS).data(Qt.ItemDataRole.UserRole)
                for index in self.table.selectionModel().selectedRows()}
        return [entry for entry in self.sheet.entries if entry.key in keys] if self.sheet else []

    def _decide(self, enters: bool) -> None:
        entries = self._selected()
        if not entries:
            self._say("Seleccione una o varias filas.", theme.AMBER)
            return
        note = self.note.text().strip()
        for entry in entries:
            entry.enters = enters
            if note:
                entry.note = note
        self._dirty = True
        self._touched.update(entry.key for entry in entries)
        self.note.clear()
        # Solo se repintan las filas marcadas: la tabla no se recorre ni pierde la selección.
        marked = {entry.key: entry for entry in entries}
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            state = self.table.item(row, ENTERS)
            entry = marked.get(state.data(Qt.ItemDataRole.UserRole))
            if entry is not None:
                self._paint_state(state, entry.enters)
                self.table.item(row, NOTE).setText(entry.note)
        self.table.blockSignals(False)
        self._show_summary()
        pending = len(self.sheet.pending)
        self._say(f"{len(entries)} marcada(s) «{'Sí' if enters else 'No'}». "
                  + (f"Faltan {pending} por validar. " if pending else "Ya no queda nada por validar. ")
                  + "Presione «Aplicar» para guardar.", theme.MUTED)

    def _note_edited(self, item: QTableWidgetItem) -> None:
        if item.column() != NOTE or self.sheet is None:
            return
        key = self.table.item(item.row(), ENTERS).data(Qt.ItemDataRole.UserRole)
        for entry in self.sheet.entries:
            if entry.key == key and entry.note != item.text().strip():
                entry.note = item.text().strip()
                self._dirty = True
                self._show_summary()

    # -- aplicar y generar ---------------------------------------------

    def _blocked(self) -> str:
        """Por qué todavía no se puede generar, o vacío."""

        if self.sheet is None:
            return "Cargue las facturas del mes."
        if self.sheet.pending:
            return f"Faltan {len(self.sheet.pending)} factura(s) por validar: márquelas Sí o No y presione Aplicar."
        if self._dirty:
            return "Hay cambios sin aplicar: presione Aplicar."
        return ""

    def _apply(self) -> None:
        if self.sheet is None:
            return
        try:
            diot.save_decisions(self.sheet, diot_folder(self.sheet.rfc))
        except OSError as error:
            self._say(f"No se pudo guardar: {error}", theme.RED)
            return
        self._dirty = False
        self._show_rows()
        pending = len(self.sheet.pending)
        if pending:
            self._say(f"Decisiones guardadas. Faltan {pending} por validar.", theme.AMBER)
        else:
            self._say("Decisiones guardadas. Ya puede generar la DIOT.", theme.GREEN)

    def _compare(self, visor_file: str = "") -> None:
        """Busca el visor en el control de pagos o en el archivo elegido antes; si no está, lo pide."""

        sheet = self.sheet
        if sheet is None:
            return
        if self._dirty:
            self._say("Hay cambios sin aplicar: presione Aplicar y después Comparativa.", theme.AMBER)
            return
        key = f"diot_visor_{sheet.rfc}"
        saved = str(self.ctx.workspace.read_config().get(key, "") or "")
        options = [visor_file] if visor_file else [
            name for name in dict.fromkeys((self._file_path(), saved)) if name and Path(name).exists()
        ]
        self.compare.setEnabled(False)
        self._say("Leyendo el visor…", theme.MUTED)

        def work():
            problem = ""
            for name in options:
                try:
                    visor = diot_visor.read_visor(name, sheet.month)
                except ValueError as error:
                    problem = str(error)
                    continue
                if visor is not None:
                    return name, visor, ""
            return "", None, problem

        def done(result) -> None:
            self.compare.setEnabled(self.sheet is not None)
            if self.sheet is not sheet:
                return  # cambió de mes o de empresa mientras se leía
            name, visor, problem = result
            if visor is None:
                self._ask_visor(visor_file, problem)
                return
            if self._dirty:
                self._say("Hay cambios sin aplicar: presione Aplicar y después Comparativa.", theme.AMBER)
                return
            if visor_file:
                config = self.ctx.workspace.read_config()
                config[key] = visor_file
                self.ctx.workspace.write_config(config)
            self._say("", theme.MUTED)
            comparison = diot_visor.compare(sheet, visor, name)
            ComparisonDialog(
                comparison, len(sheet.pending), lambda dialog: self._export_comparison(comparison, dialog), self.window
            ).exec()

        def failed(message: str) -> None:
            self.compare.setEnabled(self.sheet is not None)
            self._say(f"No se pudo leer el visor: {message}", theme.RED)

        run_in_background(work, done, failed)

    def _check_vat(self) -> None:
        """Validación de IVA del mes elegido; usa las facturas ya cargadas si son de ese mes."""

        if not self.ctx.rfc or self._loading:
            return
        if self._dirty:
            self._say("Hay cambios sin aplicar: presione Aplicar y después Validar IVA.", theme.AMBER)
            return
        from ui.pages.vat_check import VatCheckDialog  # usa este módulo

        VatCheckDialog(self.ctx, self._month_key(), self.sheet, self.window).exec()

    def _preview_vat(self) -> None:
        """Previo de IVA a una fecha; no depende del mes elegido ni de lo cargado."""

        if self.ctx.rfc:
            from ui.pages.vat_preview import VatPreviewDialog  # usa este módulo

            VatPreviewDialog(self.ctx, parent=self.window).exec()

    def _ask_visor(self, tried: str, problem: str) -> None:
        if tried:
            problem = problem or (
                f"{Path(tried).name} no tiene las tablas del visor de recibidos: la de facturas PUE y la de pagos."
            )
            self._say(problem, theme.AMBER)
            QMessageBox.warning(self, "Visor", problem)
            return
        self._say(problem or "No se encontraron las tablas del visor: elija el Excel que las tiene.", theme.AMBER)
        current = self._file_path()
        start = str(Path(current).parent) if current else str(Path.home() / "Documents")
        chosen, _ = QFileDialog.getOpenFileName(self, "Excel con los datos del visor", start, "Excel (*.xlsx *.xlsm)")
        if chosen:
            self._compare(chosen)

    @staticmethod
    def _export_comparison(comparison: diot_visor.Comparison, dialog: ComparisonDialog) -> None:
        name = f"Comparativa DIOT contra visor {comparison.rfc} {comparison.month}.xlsx"
        output = diot_folder(comparison.rfc) / comparison.month / name
        try:
            diot_visor.write_excel(comparison, output)
        except OSError as error:
            dialog.status.setStyleSheet(f"color: {theme.RED};")
            dialog.status.setText(f"No se pudo guardar (¿está abierto el Excel?): {error}")
            return
        dialog.status.setStyleSheet(f"color: {theme.GREEN};")
        dialog.status.setText(f"Excel guardado: {output.name}")
        os.startfile(str(output))  # noqa: S606

    def _generate(self) -> None:
        reason = self._blocked()
        if reason:
            if self.sheet is not None and self.sheet.pending:
                self.method.setCurrentIndex(0)
                self.filter.setCurrentText("Por validar")
            self._say(reason, theme.AMBER)
            self.window.toast.show_message(reason, "warn")
            return
        rows, warnings = diot.diot_rows(self.sheet.included)
        if not rows:
            self._say("No hay nada que declarar en el mes.", theme.AMBER)
            return
        if PreviewDialog(self.sheet, rows, warnings, self.window).exec() != QDialog.DialogCode.Accepted:
            self._say("No se generó el archivo.", theme.MUTED)
            return
        sheet, folder = self.sheet, diot_folder(self.sheet.rfc)
        month_folder = folder / sheet.month
        name = f"DIOT {sheet.rfc} {sheet.month}"
        try:
            diot.save_decisions(sheet, folder)
            text = diot.write_text(rows, month_folder / f"{name}.txt")
            diot.write_excel(sheet, month_folder / f"{name}.xlsx", rows)
            diot.save_declared(sheet, folder)
        except OSError as error:
            self._say(f"No se pudo guardar (¿está abierto el Excel?): {error}", theme.RED)
            return
        message = f"Listo: {len(rows)} renglones en {text.name}, con su Excel. Súbalo en la carga batch del SAT."
        self._say(message, theme.GREEN)
        self.window.toast.show_message(message, "ok", 8)

    def _export(self) -> None:
        sheet = self.sheet
        output = diot_folder(sheet.rfc) / sheet.month / f"Papel de trabajo DIOT {sheet.rfc} {sheet.month}.xlsx"
        self.export.setEnabled(False)

        def done(path: Path) -> None:
            self.export.setEnabled(True)
            self._say(f"Excel guardado: {path.name}", theme.GREEN)
            os.startfile(str(path))  # noqa: S606

        def failed(message: str) -> None:
            self.export.setEnabled(True)
            self._say(f"No se pudo exportar (¿está abierto el Excel?): {message}", theme.RED)

        run_in_background(lambda: diot.write_excel(sheet, output), done, failed)

    def _open_folder(self) -> None:
        if not self.ctx.rfc:
            return
        folder = diot_folder(self.ctx.rfc) / self._month_key()
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        os.startfile(str(folder))  # noqa: S606

    def _say(self, text: str, color: str) -> None:
        self.status.setStyleSheet(f"color: {color};")
        self.status.setText(text)

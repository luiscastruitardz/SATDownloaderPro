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
===============================================================================
"""

from __future__ import annotations

import os
from datetime import date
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
    QVBoxLayout,
    QWidget,
)

from reports import diot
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
        self.pick = QPushButton("Control de pagos…")
        self.pick.setToolTip(
            "Excel con una hoja que tenga las columnas UUID, Fecha Pago y Fecha CP (por ejemplo «CFDI "
            "Microsip» del Excel de Bancos), o la cédula de impuestos con hojas «MM Recibidas»."
        )
        self.clear = QPushButton("Quitar")
        self.file = QLabel("")
        self.file.setObjectName("muted")
        self.file.setWordWrap(True)
        self.load = QPushButton("Cargar facturas")
        self.load.setObjectName("primary")
        row.addWidget(self.month)
        row.addWidget(self.pick)
        row.addWidget(self.clear)
        row.addWidget(self.file, 1)
        row.addWidget(self.load)
        card.body.addLayout(row)
        self._month_index = self.month.currentIndex()
        self.month.currentIndexChanged.connect(self._month_changed)
        self.pick.clicked.connect(self._pick_file)
        self.clear.clicked.connect(lambda: self._may_discard() and self._set_file(""))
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
        self.generate = QPushButton("Generar DIOT")
        self.generate.setObjectName("primary")
        self.open_folder.clicked.connect(self._open_folder)
        self.export.clicked.connect(self._export)
        self.apply.clicked.connect(self._apply)
        self.generate.clicked.connect(self._generate)
        actions.addWidget(self.status, 1)
        for button in (self.open_folder, self.export, self.apply, self.generate):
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

    def _config_key(self) -> str:
        return f"diot_control_pagos_{self.ctx.rfc}"

    def _file_path(self) -> str:
        return str(self.ctx.workspace.read_config().get(self._config_key(), "") or "") if self.ctx.rfc else ""

    def _set_file(self, path: str) -> None:
        config = self.ctx.workspace.read_config()
        if path:
            config[self._config_key()] = path
        else:
            config.pop(self._config_key(), None)
        self.ctx.workspace.write_config(config)
        self._show_file()
        self._forget()

    def _show_file(self) -> None:
        path = self._file_path()
        self.clear.setVisible(bool(path))
        self.file.setText(f"Pagos de: {Path(path).name}" if path else "Sin control de pagos: se usan solo los XML.")
        self.file.setToolTip(path)

    def _pick_file(self) -> None:
        current = self._file_path()
        start = str(Path(current).parent) if current else str(Path.home() / "Documents")
        name, _ = QFileDialog.getOpenFileName(self, "Control de pagos o cédula de impuestos", start, "Excel (*.xlsx *.xlsm)")
        if name and self._may_discard():
            self._set_file(name)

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
        self._say("", theme.MUTED)
        self._forget()

    def _forget(self) -> None:
        """Otro mes u otro archivo: hay que volver a cargar."""

        self.sheet, self._dirty = None, False
        self._show_rows()

    # -- cargar --------------------------------------------------------

    def _load(self) -> None:
        rfc, month = self.ctx.rfc, self._month_key()
        base = self.ctx.workspace.cfdi_folder
        payments_file = self._file_path()
        if not rfc or self._loading or not self._may_discard():
            return
        if payments_file and not Path(payments_file).exists():
            self._say(f"No se encontró el control de pagos: {payments_file}", theme.RED)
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
            if sheet.review:
                self._say(f"{len(sheet.review)} aviso(s) para revisar; están en el Excel exportado.", theme.AMBER)
            else:
                self._say("", theme.MUTED)

        def failed(message: str) -> None:
            self._loading = ""
            self.load.setEnabled(True)
            self.progress.hide()
            self._say(f"No se pudo cargar: {message}", theme.RED)

        run_in_background(lambda: diot.prepare(base, rfc, month, payments_file or None, folder), done, failed)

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
        for widget in (self.filter, self.method, self.select_all, self.note, self.yes, self.no, self.export, self.apply, self.generate):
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

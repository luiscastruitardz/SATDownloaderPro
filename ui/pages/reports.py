"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/reports.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Reportes en Excel a partir de los XML descargados: complementos de pago
    y retenciones (PUE por emisión, PPD por pago), con el resumen mensual
    de retenciones en pantalla.
===============================================================================
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import QDate, QStandardPaths, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from reports import issued_payments_excel, payments_excel, withholdings_excel
from reports import diot, efos_69b, missing_xml, payroll_excel
from reports.metadata_excel import merge_metadata, metadata_to_excel
from ui import logic, theme
from ui.date_field import DateField
from ui.widgets import Card, PageHeader, run_in_background


def merged_name(paths: list[Path], rfc: str) -> str:
    """Nombre del Excel unido: lado, RFC y meses que abarca, según las carpetas."""

    sides = {
        "Recibidos" if "RecibidosMetadata" in path.parts else
        "Emitidos" if "EmitidosMetadata" in path.parts else "Varios"
        for path in paths
    }
    side = sides.pop() if len(sides) == 1 else "Recibidos y emitidos"
    months = sorted(
        path.parent.name for path in paths
        if len(path.parent.name) == 7 and path.parent.name[4] == "-"
    )
    period = ""
    if months:
        period = months[0] if months[0] == months[-1] else f"{months[0]} a {months[-1]}"
    return " ".join(part for part in ("Metadata", side, rfc, period) if part) + ".xlsx"


def reports_folder() -> Path:
    documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    folder = Path(documents or Path.home()) / "SATDownloaderPro" / "Reportes"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _qdate(value: date) -> QDate:
    return QDate(value.year, value.month, value.day)


def _pydate(value: QDate) -> date:
    return date(value.year(), value.month(), value.day())


def _period_name(start: date, end: date) -> str:
    if start.day == 1 and (end + timedelta(days=1)).day == 1 and start.strftime("%Y-%m") == end.strftime("%Y-%m"):
        return f"{start:%Y-%m}"
    return f"{start:%Y%m%d}-{end:%Y%m%d}"


def _short(value: str) -> str:
    """«2026-12-16» → «16/12/2026»."""

    return f"{value[8:10]}/{value[5:7]}/{value[:4]}" if len(value) >= 10 else value


def _money(value: Decimal) -> str:
    return f"{value:,.2f}" if value else "—"


class PeriodPicker(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.group = QButtonGroup(self)
        today = date.today()
        last_month = today.replace(day=1) - timedelta(days=1)
        self.options = {
            "Mes anterior": (last_month.replace(day=1), last_month),
            "Este mes": (today.replace(day=1), today),
            "Este año": (today.replace(month=1, day=1), today),
        }
        for name in (*self.options, "Otro"):
            chip = QPushButton(name)
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(chip)
            layout.addWidget(chip)
        self.group.buttonClicked.connect(self._chosen)
        layout.addSpacing(10)
        self.start = DateField()
        self.end = DateField()
        for widget, text in ((self.start, "Del"), (self.end, "al")):
            widget.setMaximumDate(QDate.currentDate())
            label = QLabel(text)
            label.setObjectName("muted")
            layout.addWidget(label)
            layout.addWidget(widget)
        layout.addStretch()
        # La final nunca antes que la inicial; al cambiar la inicial a mano,
        # la final toma la misma fecha.
        self.start.dateChanged.connect(lambda value: self.end.setMinimumDate(value))
        self.start.edited.connect(self._start_edited)
        self.end.edited.connect(lambda _: self._custom())
        self.group.buttons()[0].setChecked(True)
        self._chosen(self.group.buttons()[0])

    def _chosen(self, button) -> None:
        period = self.options.get(button.text())
        if period:
            self.start.setDate(_qdate(period[0]))
            self.end.setDate(_qdate(period[1]))

    def _start_edited(self, value: QDate) -> None:
        self.end.setDate(value)
        self._custom()

    def _custom(self) -> None:
        self.group.buttons()[-1].setChecked(True)

    def period(self) -> tuple[date, date]:
        return _pydate(self.start.date()), _pydate(self.end.date())


class ReportCard(Card):
    def __init__(self, title: str, hint: str, button_text: str) -> None:
        super().__init__(title, hint)
        self.period = PeriodPicker()
        self.body.addWidget(self.period)
        self.options = QHBoxLayout()
        self.options.setSpacing(18)
        self.body.addLayout(self.options)

        row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedWidth(160)
        self.progress.hide()
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        row.addWidget(self.progress)
        self.open_file = QPushButton("Abrir Excel")
        self.open_file.hide()
        self.run = QPushButton(button_text)
        self.run.setObjectName("primary")
        self.run.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(self.open_file)
        row.addWidget(self.run)
        self.body.addLayout(row)
        self.output: Path | None = None
        self.open_file.clicked.connect(lambda: self.output and os.startfile(str(self.output)))  # noqa: S606

    def working(self, text: str) -> None:
        self.run.setEnabled(False)
        self.open_file.hide()
        self.progress.show()
        self.status.setStyleSheet("")
        self.status.setText(text)

    def finished(self, text: str, output: Path | None = None, error: bool = False) -> None:
        self.run.setEnabled(True)
        self.progress.hide()
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {theme.RED};" if error else f"color: {theme.GREEN};")
        self.output = output
        self.open_file.setVisible(output is not None)


class ReportsPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)
        layout.addWidget(
            PageHeader(
                "Reportes",
                "Excel hechos con los XML que ya están en su carpeta. Se guardan en "
                f"Documentos\\SATDownloaderPro\\Reportes.",
            )
        )

        # Complementos de pago
        self.payments = ReportCard(
            "Complementos de pago",
            "Un renglón por cada factura pagada, ordenado por fecha de emisión. Recibidos: las columnas "
            "de extraer_pagos más el Total. Emitidos: las de extraer_complementos_pagos, con el "
            "desglose de IVA 16 %, 8 %, 0 %, exento y retenciones.",
            "Generar Excel",
        )
        self.pay_received = QRadioButton("Recibidos")
        self.pay_received.setChecked(True)
        self.pay_issued = QRadioButton("Emitidos")
        side = QButtonGroup(self)
        side.addButton(self.pay_received)
        side.addButton(self.pay_issued)
        self.payments.options.addWidget(self.pay_received)
        self.payments.options.addWidget(self.pay_issued)
        self.payments.options.addStretch()
        self.payments.run.clicked.connect(self._payments)
        layout.addWidget(self.payments)

        # Retenciones
        self.withholdings = ReportCard(
            "Retenciones de impuestos",
            "Facturas con ISR, IVA o IEPS retenidos, separadas en Recibidos y Emitidos. "
            "PUE cuenta en el mes de emisión; PPD en el mes de pago (según el complemento). "
            "Importes en pesos.",
            "Calcular y generar Excel",
        )
        self.withholdings.run.clicked.connect(self._withholdings)
        self.summary_box = QVBoxLayout()
        self.summary_box.setSpacing(14)
        self.withholdings.body.addLayout(self.summary_box)
        layout.addWidget(self.withholdings)

        # Nóminas
        self.payroll = ReportCard(
            "Nóminas",
            "Un renglón por recibo de nómina emitido, con cada percepción, deducción y otro "
            "pago en su columna, más las hojas «Validaciones» y «Catalogos». Periodo por la "
            "fecha del CFDI.",
            "Generar Excel",
        )
        self.payroll.run.clicked.connect(self._payroll)
        layout.addWidget(self.payroll)

        # DIOT
        self.diot = ReportCard(
            "DIOT (operaciones con proveedores)",
            "Un renglón por proveedor con los 54 campos de la carga batch del SAT, más el archivo "
            "de texto (.txt) de cada mes listo para subir. Entran los actos pagados: facturas PUE, "
            "facturas PPD por su complemento de pago y notas de crédito como devoluciones. "
            "Opcional: su control de pagos (Excel de Bancos) o su cédula de impuestos, para "
            "tomar de ahí qué facturas se pagaron en el mes.",
            "Generar DIOT",
        )
        self.diot_file = QLabel("")
        self.diot_file.setObjectName("muted")
        self.diot_file.setWordWrap(True)
        self.diot_pick = QPushButton("Control de pagos…")
        self.diot_pick.setToolTip(
            "Excel con una hoja que tenga las columnas UUID, Fecha Pago y Fecha CP "
            "(por ejemplo «CFDI Microsip» del Excel de Bancos), o la cédula de impuestos "
            "con hojas «MM Recibidas»."
        )
        self.diot_clear = QPushButton("Quitar")
        self.diot_pick.clicked.connect(self._diot_pick)
        self.diot_clear.clicked.connect(lambda: self._diot_set_file(""))
        self.diot.options.addWidget(self.diot_pick)
        self.diot.options.addWidget(self.diot_clear)
        self.diot.options.addWidget(self.diot_file, 1)
        self.diot.run.clicked.connect(self._diot)
        layout.addWidget(self.diot)

        # Lista 69-B
        self.efos = ReportCard(
            "Lista 69-B del SAT (EFOS)",
            "Revisa sus empresas y los proveedores de los XML recibidos del periodo contra las "
            "listas 69-B (operaciones inexistentes) y 69-B Bis del SAT. Las listas se descargan "
            "del SAT al generar; sin internet se usa la última copia guardada.",
            "Descargar listas y revisar",
        )
        self.efos_all = QCheckBox("Todas las empresas")
        self.efos_all.setChecked(True)
        self.efos_all.setToolTip("Si se quita, solo revisa la empresa elegida arriba.")
        self.efos.options.addWidget(self.efos_all)
        self.efos.options.addStretch()
        self.efos.run.clicked.connect(self._efos)
        layout.addWidget(self.efos)

        # XML faltantes
        self.missing = ReportCard(
            "XML faltantes contra la metadata",
            "Cruza la metadata guardada de la empresa (Recibidos y Emitidos) con los XML "
            "descargados y lista los folios del periodo que no tienen su XML, vigentes y "
            "cancelados. Periodo por la fecha de emisión.",
            "Validar y generar Excel",
        )
        self.missing.run.clicked.connect(self._missing)
        layout.addWidget(self.missing)

        # Metadata a Excel
        self.metadata = ReportCard(
            "Metadata a Excel",
            "Convierte archivos de metadata (.txt) ya guardados en Excel, separados por «~» "
            "en columnas. El Excel queda junto a cada archivo, con el mismo nombre. "
            "Las metadatas nuevas ya se convierten solas al descargarlas.",
            "Elegir archivos…",
        )
        self.metadata.period.hide()
        self.merge = QCheckBox("Unir los archivos elegidos en un solo Excel (sin repetir folios)")
        self.merge.setChecked(True)
        self.merge.setToolTip(
            "Por ejemplo, los 12 meses del año en un archivo. Se guarda en la carpeta de reportes."
        )
        self.metadata.options.addWidget(self.merge)
        self.metadata.options.addStretch()
        self.metadata.run.clicked.connect(self._metadata)
        layout.addWidget(self.metadata)
        layout.addStretch()

    def refresh(self) -> None:
        enabled = bool(self.ctx.rfc)
        self.payments.run.setEnabled(enabled)
        self.withholdings.run.setEnabled(enabled)
        self.metadata.run.setEnabled(enabled)
        self.payroll.run.setEnabled(enabled)
        self.missing.run.setEnabled(enabled)
        self.efos.run.setEnabled(enabled)
        self.diot.run.setEnabled(enabled)
        self.diot_pick.setEnabled(enabled)
        self._diot_show()

    # ------------------------------------------------------------------

    def _side_folder(self, side: str) -> Path:
        return self.ctx.workspace.cfdi_folder / side / self.ctx.rfc

    def _payments(self) -> None:
        start, end = self.payments.period.period()
        side = "Recibidos" if self.pay_received.isChecked() else "Emitidos"
        folder = self._side_folder(side)
        rfc = self.ctx.rfc
        output = reports_folder() / f"Complementos de pago {side} {rfc} {_period_name(start, end)}.xlsx"

        if not folder.exists():
            self.payments.finished(f"No hay XML {side.lower()} en {folder}.", error=True)
            return

        self.payments.working(f"Leyendo XML de {folder}…")

        module = payments_excel if side == "Recibidos" else issued_payments_excel
        collect = (
            payments_excel.collect_payments if side == "Recibidos"
            else issued_payments_excel.collect_issued_payments
        )

        def job():
            result = collect(folder, start, end)
            module.write_excel(result, output)
            return result

        def done(result) -> None:
            files = result.payment_files
            text = (
                f"{files:,} complementos, {len(result.rows):,} renglones de {result.xml_count:,} XML leídos."
            )
            if result.errors:
                text += f" {len(result.errors):,} archivo(s) no se pudieron leer (hoja «Errores»)."
            self.payments.finished(text, output)

        run_in_background(job, done, lambda message: self.payments.finished(self._error(message), error=True))

    def _payroll(self) -> None:
        start, end = self.payroll.period.period()
        rfc = self.ctx.rfc
        folder = self._side_folder("Emitidos")
        output = reports_folder() / f"Nominas {rfc} {_period_name(start, end)}.xlsx"
        if not folder.exists():
            self.payroll.finished(f"No hay XML emitidos en {folder}.", error=True)
            return
        self.payroll.working(f"Leyendo XML emitidos de {folder}…")

        def job():
            result = payroll_excel.collect_payroll(folder, start, end)
            payroll_excel.write_excel(result, output)
            return result

        def done(result) -> None:
            if not result.rows:
                self.payroll.finished(
                    f"No hay recibos de nómina en el periodo ({result.xml_count:,} XML leídos).",
                    output, error=True,
                )
                return
            text = f"{len(result.rows):,} recibos de nómina de {result.xml_count:,} XML leídos."
            if result.validations:
                text += f" {len(result.validations):,} aviso(s) en la hoja «Validaciones»."
            if result.copies:
                text += f" Se omitieron {len(result.copies):,} copia(s) de XML ya leídos."
            if result.errors:
                text += f" {len(result.errors):,} archivo(s) no se pudieron leer (hoja «Errores»)."
            self.payroll.finished(text, output)

        run_in_background(job, done, lambda message: self.payroll.finished(self._error(message), error=True))

    # -- DIOT ----------------------------------------------------------

    def _diot_key(self) -> str:
        return f"diot_control_pagos_{self.ctx.rfc}"

    def _diot_path(self) -> str:
        if not self.ctx.rfc:
            return ""
        return str(self.ctx.workspace.read_config().get(self._diot_key(), "") or "")

    def _diot_set_file(self, path: str) -> None:
        config = self.ctx.workspace.read_config()
        if path:
            config[self._diot_key()] = path
        else:
            config.pop(self._diot_key(), None)
        self.ctx.workspace.write_config(config)
        self._diot_show()

    def _diot_show(self) -> None:
        path = self._diot_path()
        self.diot_clear.setVisible(bool(path))
        self.diot_file.setText(
            f"Pagos de: {Path(path).name}" if path else "Sin control de pagos: se usan solo los XML."
        )
        self.diot_file.setToolTip(path)

    def _diot_pick(self) -> None:
        current = self._diot_path()
        start = str(Path(current).parent) if current else str(Path.home() / "Documents")
        name, _ = QFileDialog.getOpenFileName(
            self, "Control de pagos o cédula de impuestos", start, "Excel (*.xlsx *.xlsm)"
        )
        if name:
            self._diot_set_file(name)

    def _diot(self) -> None:
        start, end = self.diot.period.period()
        rfc = self.ctx.rfc
        base = self.ctx.workspace.cfdi_folder
        folder = base / "Recibidos" / rfc
        payments_file = self._diot_path()
        output = reports_folder() / f"DIOT {rfc} {_period_name(start, end)}.xlsx"
        if not folder.exists():
            self.diot.finished(f"No hay XML recibidos en {folder}.", error=True)
            return
        if payments_file and not Path(payments_file).exists():
            self.diot.finished(f"No se encontró el control de pagos {payments_file}.", error=True)
            return
        self.diot.working("Leyendo XML recibidos" + (" y el control de pagos…" if payments_file else "…"))

        def job():
            result = diot.make_diot(base, rfc, start, end, payments_file or None)
            texts = diot.write_excel(result, output)
            return result, texts

        def done(value) -> None:
            result, texts = value
            rows = sum(len(month.rows) for month in result.months)
            sources = sorted({month.source for month in result.months})
            text = (
                f"{rows:,} renglones de DIOT en {len(result.months)} mes(es) "
                f"({', '.join(sources).lower()}). Archivo(s) de texto junto al Excel: "
                + ", ".join(path.name for path in texts) + "."
            )
            if result.review:
                text += f" {len(result.review):,} aviso(s) en la hoja «Revisar»."
            if not result.metadata_rows:
                text += " Sin metadata guardada: no se pudieron quitar los cancelados."
            self.diot.finished(text, output, error=rows == 0)

        run_in_background(job, done, lambda message: self.diot.finished(self._error(message), error=True))

    def _efos(self) -> None:
        start, end = self.efos.period.period()
        base = self.ctx.workspace.cfdi_folder
        saved = self.ctx.companies()
        companies = [
            (item.rfc, item.name) for item in saved
            if self.efos_all.isChecked() or item.rfc == self.ctx.rfc
        ]
        who = "Empresas" if len(companies) > 1 else self.ctx.rfc
        output = reports_folder() / f"Lista 69-B {who} {_period_name(start, end)}.xlsx"
        lists_folder = reports_folder().parent / "Listas SAT"
        self.efos.working("Descargando las listas 69-B y 69-B Bis del SAT…")

        def job():
            lists, notes = efos_69b.load_lists(lists_folder)
            result = efos_69b.check(base, companies, start, end, lists, notes)
            efos_69b.write_excel(result, start, end, output)
            return result

        def done(result) -> None:
            dates = ", ".join(f"{item.article} al {item.updated}" for item in result.lists if item.updated)
            own = [f"{rfc}: {' / '.join(i.status for i in listed)}" for rfc, _n, listed in result.companies if listed]
            flagged = result.flagged
            counts = {}
            for supplier in flagged:
                counts[supplier.worst] = counts.get(supplier.worst, 0) + 1
            text = (
                f"Listas {dates}. {len(result.suppliers):,} proveedores revisados "
                f"({result.xml_count:,} XML recibidos). "
            )
            text += ("Empresas en lista: " + "; ".join(own) + ". ") if own else "Sus empresas no están en las listas. "
            if flagged:
                text += "Proveedores en lista: " + ", ".join(f"{n} {s.lower()}" for s, n in counts.items()) + "."
            else:
                text += "Ningún proveedor está en las listas."
            if result.notes:
                text += " " + " ".join(result.notes)
            serious = own or any(s.worst in ("Definitivo", "Presunto") for s in flagged)
            self.efos.finished(text, output, error=bool(serious))

        run_in_background(job, done, lambda message: self.efos.finished(self._error(message), error=True))

    def _missing(self) -> None:
        start, end = self.missing.period.period()
        rfc = self.ctx.rfc
        base = self.ctx.workspace.cfdi_folder
        output = reports_folder() / f"XML faltantes {rfc} {_period_name(start, end)}.xlsx"
        self.missing.working("Leyendo la metadata y los XML descargados…")

        def job():
            results = missing_xml.check_missing(base, rfc, start, end)
            missing_xml.write_excel(results, output)
            return results

        def done(results) -> None:
            if not any(item.metadata_files for item in results):
                self.missing.finished(
                    "No hay metadata guardada de esta empresa. Descárgala primero "
                    "(Descarga masiva o WebService, opción Metadata).",
                    error=True,
                )
                return
            parts = []
            for item in results:
                if not item.metadata_files:
                    parts.append(f"{item.direction}: sin metadata guardada")
                elif not item.in_metadata:
                    parts.append(f"{item.direction}: la metadata no tiene folios del periodo")
                else:
                    parts.append(
                        f"{item.direction}: faltan {len(item.missing_valid):,} vigentes y "
                        f"{len(item.missing_cancelled):,} cancelados de {item.in_metadata:,} "
                        f"(metadata del {_short(item.first)} al {_short(item.last)})"
                    )
            missing = sum(len(item.missing_valid) for item in results)
            self.missing.finished(". ".join(parts) + ".", output, error=missing > 0)

        run_in_background(job, done, lambda message: self.missing.finished(self._error(message), error=True))

    def _metadata(self) -> None:
        base = self.ctx.workspace.cfdi_folder
        start = base / "RecibidosMetadata" / self.ctx.rfc
        while not start.exists() and start != base.parent:
            start = start.parent
        files, _ = QFileDialog.getOpenFileNames(
            self, "Archivos de metadata", str(start), "Metadata del SAT (*.txt)"
        )
        if not files:
            return
        if self.merge.isChecked() and len(files) > 1:
            self._merge_metadata(files)
            return
        self.metadata.working(f"Convirtiendo {len(files)} archivo(s)…")

        def job():
            done_files, problems = [], []
            for name in files:
                try:
                    done_files.append(metadata_to_excel(name))
                except Exception as error:  # noqa: BLE001 - se informa por archivo
                    problems.append(f"{Path(name).name}: {error}")
            return done_files, problems

        def done(result) -> None:
            outputs, problems = result
            text = f"{len(outputs)} Excel generado(s) junto a sus archivos."
            if problems:
                text += " No se pudo con: " + "; ".join(problems[:5])
            self.metadata.finished(text, outputs[0] if outputs else None, error=not outputs)

        run_in_background(job, done, lambda message: self.metadata.finished(self._error(message), error=True))

    def _merge_metadata(self, files: list[str]) -> None:
        paths = [Path(name) for name in files]
        output = reports_folder() / merged_name(paths, self.ctx.rfc)
        self.metadata.working(f"Uniendo {len(paths)} archivos…")

        def done(result) -> None:
            text = f"{result.rows:,} CFDI de {result.files} archivos en un solo Excel"
            if result.cancelled:
                text += f" ({result.cancelled:,} cancelados)"
            text += "."
            if result.repeated:
                text += f" {result.repeated:,} renglones repetidos se tomaron una sola vez."
            self.metadata.finished(text, result.output)

        run_in_background(
            lambda: merge_metadata(paths, output),
            done,
            lambda message: self.metadata.finished(self._error(message), error=True),
        )

    def _withholdings(self) -> None:
        start, end = self.withholdings.period.period()
        rfc = self.ctx.rfc
        received, issued = self._side_folder("Recibidos"), self._side_folder("Emitidos")
        output = reports_folder() / f"Retenciones {rfc} {_period_name(start, end)}.xlsx"
        self.withholdings.working("Leyendo XML recibidos y emitidos…")
        self._clear_summary()

        def job():
            merged = withholdings_excel.WithholdingsResult(rfc=rfc)
            for folder in (received, issued):
                if folder.exists():
                    part = withholdings_excel.collect_withholdings(folder, rfc, start, end)
                    merged.invoices.extend(part.invoices)
                    merged.payments.extend(part.payments)
                    merged.errors.extend(part.errors)
                    merged.xml_count += part.xml_count
            withholdings_excel.write_excel(merged, output)
            return merged

        def done(result) -> None:
            text = (
                f"{len(result.invoices):,} facturas con retención y {len(result.payments):,} pagos PPD, "
                f"de {result.xml_count:,} XML leídos."
            )
            if result.errors:
                text += f" {len(result.errors):,} archivo(s) no se pudieron leer (hoja «Errores»)."
            self.withholdings.finished(text, output)
            self._show_summary(result)

        run_in_background(job, done, lambda message: self.withholdings.finished(self._error(message), error=True))

    @staticmethod
    def _error(message: str) -> str:
        if "Permission denied" in message or "Errno 13" in message:
            return "No se pudo guardar el Excel: probablemente está abierto. Ciérrelo y vuelva a intentar."
        return f"No se pudo generar: {message}"

    # ------------------------------------------------------------------

    def _clear_summary(self) -> None:
        while self.summary_box.count():
            item = self.summary_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _show_summary(self, result) -> None:
        monthly = result.monthly()
        for side in (withholdings_excel.RECEIVED, withholdings_excel.ISSUED):
            months = monthly[side]
            box = QWidget()
            grid = QGridLayout(box)
            grid.setContentsMargins(0, 6, 0, 0)
            grid.setHorizontalSpacing(18)
            grid.setVerticalSpacing(6)
            title = QLabel(f"Retenciones {side.lower()}")
            title.setStyleSheet("font-weight: 600; font-size: 11pt;")
            grid.addWidget(title, 0, 0, 1, 7)

            if not months:
                empty = QLabel("Sin retenciones en el periodo.")
                empty.setObjectName("muted")
                grid.addWidget(empty, 1, 0, 1, 7)
                self.summary_box.addWidget(box)
                continue

            headers = ["Mes"]
            for tax in withholdings_excel.SUMMARY_TAXES:
                headers += [f"{tax} PUE", f"{tax} PPD"]
            for column, text in enumerate(headers):
                label = QLabel(text)
                label.setObjectName("kpiLabel")
                label.setAlignment(Qt.AlignmentFlag.AlignRight if column else Qt.AlignmentFlag.AlignLeft)
                grid.addWidget(label, 1, column)

            totals = [Decimal(0)] * (len(headers) - 1)
            row = 2
            for month in sorted(months):
                grid.addWidget(QLabel(logic.month_label(month, long=True).capitalize()), row, 0)
                for column, key in enumerate(headers[1:]):
                    value = months[month].get(key, Decimal(0))
                    totals[column] += value
                    label = QLabel(_money(value))
                    label.setAlignment(Qt.AlignmentFlag.AlignRight)
                    grid.addWidget(label, row, column + 1)
                row += 1

            total = QLabel("Total")
            total.setStyleSheet("font-weight: 600;")
            grid.addWidget(total, row, 0)
            for column, value in enumerate(totals):
                label = QLabel(_money(value))
                label.setAlignment(Qt.AlignmentFlag.AlignRight)
                label.setStyleSheet(f"font-weight: 600; color: {theme.PRIMARY};")
                grid.addWidget(label, row, column + 1)
            self.summary_box.addWidget(box)

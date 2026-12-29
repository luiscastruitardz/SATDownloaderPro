"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/dashboard.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Panel: indicadores, mapa de cobertura (últimos 12 meses o un año
    elegido) con la validación de la metadata contra los XML, y actividad
    reciente.
===============================================================================
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core import scheduled_task
from models.enums import SatRequestState
from reports import missing_xml
from reports.missing_xml import DIRECTIONS, metadata_folder
from ui import logic, theme
from ui.widgets import Card, KpiCard, PageHeader, run_in_background

WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class CoverageTile(QPushButton):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(46)
        self.setMinimumWidth(58)
        self.folder = None
        self.clicked.connect(self._open)

    def set(self, count: int, top: int, folder, open_request: bool) -> None:
        self.folder = folder
        if count == 0:
            background, color = theme.SLATE_SOFT, theme.SOFT
            text = "—"
        else:
            level = min(len(theme.HEAT) - 1, int(count / max(top, 1) * (len(theme.HEAT) - 0.01)))
            background = theme.HEAT[level]
            color = "white" if level >= 3 else theme.TEXT
            text = f"{count:,}"
        border = f"2px solid {theme.AMBER}" if open_request else "1px solid transparent"
        self.setText(text)
        self.setStyleSheet(
            f"QPushButton {{ background: {background}; color: {color}; border: {border};"
            "border-radius: 9px; font-weight: 600; padding: 0; }"
            f"QPushButton:hover {{ border: 2px solid {theme.PRIMARY}; }}"
        )
        tip = f"{count:,} XML" if count else "Sin XML"
        if open_request:
            tip += "\nHay una descarga en proceso para este mes"
        self.setToolTip(tip + "\nClic para abrir la carpeta")

    def _open(self) -> None:
        if self.folder is None:
            return
        try:
            target = self.folder if self.folder.exists() else self.folder.parent
            if target.exists():
                os.startfile(str(target))  # noqa: S606 (abre el Explorador de Windows)
        except OSError:
            pass  # carpeta de red sin acceso


class CheckTile(QLabel):
    """Validación de un mes: metadata (vigentes) contra XML descargados."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(28)
        self.setMinimumWidth(58)
        self.set(None)

    def set(self, check, loading: bool = False) -> None:
        if loading:
            background, color, text, tip = "transparent", theme.SOFT, "…", "Validando…"
        elif check is None:
            background, color, text = "transparent", theme.SOFT, "—"
            tip = "Sin metadata de este mes (o sin CFDI vigentes)"
        elif check.missing == 0:
            background, color, text = theme.GREEN_SOFT, theme.GREEN, "✓ Completo"
            tip = f"Completo: {check.valid:,} CFDI vigentes en la metadata, todos con XML"
        else:
            background, color, text = theme.RED_SOFT, theme.RED, f"Faltan {check.missing:,}"
            tip = (
                f"Faltan {check.missing:,} XML de {check.valid:,} CFDI vigentes en la metadata.\n"
                "Detalle en Reportes › XML faltantes contra la metadata"
            )
        self.setText(text)
        self.setToolTip(tip)
        self.setStyleSheet(
            f"background: {background}; color: {color}; border-radius: 7px;"
            "font-weight: 600; font-size: 8.5pt;"
        )


class DashboardPage(QWidget):
    def __init__(self, ctx, window) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)

        self.header = PageHeader("", "")
        download = QPushButton("  Nueva descarga")
        download.setObjectName("primary")
        download.setCursor(Qt.CursorShape.PointingHandCursor)
        download.clicked.connect(self._go_download)
        self.header.actions.addWidget(download)
        layout.addWidget(self.header)

        kpis = QHBoxLayout()
        kpis.setSpacing(16)
        self.kpi_month = KpiCard("calendar", "XML de este mes")
        self.kpi_open = KpiCard("sync", "En proceso en el SAT", theme.BLUE)
        self.kpi_auto = KpiCard("clock", "Descarga automática", theme.VIOLET)
        self.kpi_fiel = KpiCard("key", "e.firma", theme.AMBER)
        for card in (self.kpi_month, self.kpi_open, self.kpi_auto, self.kpi_fiel):
            kpis.addWidget(card, 1)
        layout.addLayout(kpis)

        self.folder_card = Card("Carpeta de red")
        self.folder_text = QLabel("")
        self.folder_text.setWordWrap(True)
        self.folder_retry = QPushButton("Reintentar")
        self.folder_retry.clicked.connect(self._retry_folder)
        line = QHBoxLayout()
        line.addWidget(self.folder_text, 1)
        line.addWidget(self.folder_retry)
        self.folder_card.body.addLayout(line)
        self.folder_card.hide()
        layout.addWidget(self.folder_card)

        self.coverage_card = self._coverage_card()
        layout.addWidget(self.coverage_card)

        self.activity = Card("Actividad reciente", "Las últimas solicitudes al SAT de esta empresa.")
        self.activity_rows = QVBoxLayout()
        self.activity_rows.setSpacing(2)
        self.activity.body.addLayout(self.activity_rows)
        layout.addWidget(self.activity)
        layout.addStretch()

        if ctx.profile.restricted:
            # Equipo de pólizas: sin e.firma, WebService ni descarga automática.
            for widget in (self.kpi_open, self.kpi_auto, self.kpi_fiel, self.activity):
                widget.hide()

    # ------------------------------------------------------------------

    def _coverage_card(self) -> Card:
        card = Card(
            "Cobertura",
            "XML guardados por mes en la carpeta de descargas. Los meses en gris no tienen "
            "XML; un borde ámbar indica una descarga en proceso. Clic en un mes para abrir su carpeta. "
            "«Metadata vs XML» (si hay metadata guardada) compara los CFDI vigentes de la metadata "
            "(sin cancelados) con los XML descargados.",
        )
        self.coverage_title = card.head.itemAt(0).widget()
        self.year = QComboBox()
        self.year.setMinimumWidth(170)
        self.year.currentIndexChanged.connect(lambda _index: self._year_changed())
        card.head.addWidget(QLabel("Periodo"))
        card.head.addWidget(self.year)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(8)
        self.month_labels = []
        self.tiles = {}
        self.checks = {}
        for column in range(12):
            label = QLabel()
            label.setObjectName("muted")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.grid.addWidget(label, 0, column + 1)
            self.month_labels.append(label)
        for row, side in enumerate(("Recibidos", "Emitidos"), start=1):
            name = QLabel(side)
            name.setStyleSheet("font-weight: 600;")
            name.setFixedWidth(84)
            self.grid.addWidget(name, row, 0)
            for column in range(12):
                tile = CoverageTile()
                self.grid.addWidget(tile, row, column + 1)
                self.tiles[(side, column)] = tile
        caption = self.check_caption = QLabel("Metadata vs XML")
        caption.setObjectName("muted")
        caption.setStyleSheet("font-weight: 600; padding-top: 6px;")
        self.grid.addWidget(caption, 3, 0, 1, 13)
        self.check_names = []
        for row, side in enumerate(("Recibidos", "Emitidos"), start=4):
            name = QLabel(side)
            name.setFixedWidth(84)
            self.grid.addWidget(name, row, 0)
            self.check_names.append(name)
            for column in range(12):
                tile = CheckTile()
                self.grid.addWidget(tile, row, column + 1)
                self.checks[(side, column)] = tile
        card.body.addLayout(self.grid)

        legend = QHBoxLayout()
        legend.addStretch()
        legend.addWidget(QLabel("Menos"))
        for color in (theme.SLATE_SOFT, *theme.HEAT):
            swatch = QLabel()
            swatch.setFixedSize(18, 12)
            swatch.setStyleSheet(f"background: {color}; border-radius: 3px;")
            legend.addWidget(swatch)
        legend.addWidget(QLabel("Más"))
        for widget_index in range(legend.count()):
            item = legend.itemAt(widget_index).widget()
            if isinstance(item, QLabel) and item.text():
                item.setObjectName("muted")
        card.body.addLayout(legend)
        return card

    def _go_download(self) -> None:
        if self.ctx.profile.restricted:
            from ui.pages.portal import PortalPage

            self.window.go_to(PortalPage)
            return
        from ui.pages.downloads import DownloadsPage

        self.window.go_to(DownloadsPage)

    # ------------------------------------------------------------------

    def refresh(self) -> None:
        now = datetime.now()
        companies = {item.rfc: item for item in self.ctx.companies()}
        company = companies.get(self.ctx.rfc)

        self.header.title.setText(logic.greeting(now))
        subtitle = (
            (f"{company.name} · " if company else "")
            + f"hoy es {WEEKDAYS[now.weekday()]} {now.day} de "
            f"{logic.MONTHS_LONG[now.month - 1]} de {now.year}."
            + ("" if company else " Agregue una e.firma en «Empresas y e.firma» para empezar.")
        )
        self.header.subtitle.setText(subtitle[:1].upper() + subtitle[1:])

        if not self._folder_ready():
            return
        rfc = self.ctx.rfc
        base = self.ctx.workspace.cfdi_folder
        self._fill_years(base, rfc, now.date())
        current = f"{now:%Y-%m}"
        current_counts = logic.coverage(base, rfc, [current]) if rfc else {}
        received = current_counts.get(("Recibidos", current), 0)
        issued = current_counts.get(("Emitidos", current), 0)
        self.kpi_month.set(f"{received + issued:,}", f"Recibidos {received:,} · Emitidos {issued:,}")

        requests = [r for r in self.ctx.store.list_requests() if r.rfc == rfc]
        open_requests = [r for r in requests if r.state.is_open]
        stalled = sum(1 for r in open_requests if r.state is SatRequestState.STALLED)
        self.kpi_open.set(
            str(len(open_requests)),
            (f"{stalled} atorada(s): conviene pedirlas de nuevo" if stalled
             else "La app verifica y descarga sola" if open_requests else "Nada pendiente"),
            theme.AMBER if stalled else None,
        )

        if company and company.valid_until:
            valid = date.fromisoformat(company.valid_until)
            days = (valid - now.date()).days
            color = theme.RED if days <= 30 else theme.AMBER if days <= 90 else None
            self.kpi_fiel.set(f"{days:,} días", f"Vence el {logic.fmt_date(valid)}", color)
        else:
            self.kpi_fiel.set("Sin e.firma", "Agréguela en «Empresas y e.firma»", theme.RED)

        self.open_requests = open_requests
        self._show_coverage()
        if not self.ctx.profile.restricted:
            self._fill_activity(requests[:6], now)
            self._load_task_status()

    def _retry_folder(self) -> None:
        self.ctx.check_folder()
        self._folder_ready()

    def _folder_ready(self) -> bool:
        """Sin acceso a la carpeta de red no se lee nada: cada intento fallido puede bloquear la cuenta."""

        problem = self.ctx.folder_problem
        if problem is None:
            self.ctx.check_folder()
        ready = problem == ""
        self.folder_card.setVisible(not ready)
        self.coverage_card.setVisible(ready)
        self.kpi_month.setVisible(ready)
        self.folder_retry.setVisible(bool(problem))
        self.folder_text.setText(problem or "Revisando el acceso a la carpeta…")
        self.folder_text.setStyleSheet(f"color: {theme.RED};" if problem else "")
        return ready

    def _fill_years(self, base, rfc, today: date) -> None:
        chosen = self.year.currentData()
        years = logic.coverage_years(base, rfc, today) if rfc else [today.year]
        self.year.blockSignals(True)
        self.year.clear()
        self.year.addItem("Últimos 12 meses", None)
        for year in years:
            self.year.addItem(str(year), year)
        index = self.year.findData(chosen) if chosen is not None else 0
        self.year.setCurrentIndex(max(index, 0))
        self.year.blockSignals(False)

    def _year_changed(self) -> None:
        if hasattr(self, "open_requests"):
            self._show_coverage()

    def _show_coverage(self) -> None:
        rfc = self.ctx.rfc
        base = self.ctx.workspace.cfdi_folder
        year = self.year.currentData()
        if year is None:
            months = logic.last_months(datetime.now().date())
            self.coverage_title.setText("Cobertura de los últimos 12 meses")
        else:
            months = logic.year_months(year)
            self.coverage_title.setText(f"Cobertura de {year}")
        counts = logic.coverage(base, rfc, months) if rfc else {}
        self._fill_coverage(months, counts, self.open_requests, base, rfc)
        self._load_checks(base, rfc, months)

    def _load_checks(self, base, rfc, months) -> None:
        # Sin metadata guardada de la empresa (por ejemplo, en un equipo de
        # pólizas que solo ve la carpeta de XML) no se muestran los renglones.
        try:
            has_metadata = bool(rfc) and any(
                metadata_folder(base, side, rfc).is_dir() for side in DIRECTIONS
            )
        except OSError:
            has_metadata = False
        for widget in (self.check_caption, *self.check_names, *self.checks.values()):
            widget.setVisible(has_metadata)
        for tile in self.checks.values():
            tile.set(None, loading=has_metadata)
        if not has_metadata:
            return
        key = (rfc, tuple(months))
        self._checks_key = key

        def show(checks) -> None:
            for column, month in enumerate(months):
                for side in ("Recibidos", "Emitidos"):
                    self.checks[(side, column)].set(checks.get((side, month)))

        # Lo validado hace menos de 2 minutos se reutiliza, y no se lanza
        # otra validación igual mientras corre una.
        cache = getattr(self, "_checks_cache", {})
        self._checks_cache = cache
        saved = cache.get(key)
        if saved and (datetime.now() - saved[0]).total_seconds() < 120:
            show(saved[1])
            return
        running = getattr(self, "_checks_running", set())
        self._checks_running = running
        if key in running:
            return
        running.add(key)

        def done(checks) -> None:
            running.discard(key)
            cache[key] = (datetime.now(), checks)
            if getattr(self, "_checks_key", None) == key:
                show(checks)  # si cambió de empresa o de año, no se pinta

        def failed(_message) -> None:
            running.discard(key)
            if getattr(self, "_checks_key", None) == key:
                for tile in self.checks.values():
                    tile.set(None)

        run_in_background(lambda: missing_xml.month_checks(base, rfc, months), done, failed)

    def _fill_coverage(self, months, counts, open_requests, base, rfc) -> None:
        top = max(counts.values(), default=0)
        open_months = set()
        for request in open_requests:
            side = logic.SIDE_FOLDER[request.direction]
            for month in months:
                first = date.fromisoformat(f"{month}-01")
                last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
                if request.start_at.date() <= last and request.end_at.date() >= first:
                    open_months.add((side, month))

        for column, month in enumerate(months):
            self.month_labels[column].setText(logic.month_label(month))
            for side in ("Recibidos", "Emitidos"):
                self.tiles[(side, column)].set(
                    counts.get((side, month), 0),
                    top,
                    base / side / rfc / month if rfc else None,
                    (side, month) in open_months,
                )

    def _fill_activity(self, requests, now) -> None:
        while self.activity_rows.count():
            item = self.activity_rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not requests:
            empty = QLabel("Todavía no hay solicitudes. Use «Nueva descarga» para pedir sus XML al SAT.")
            empty.setObjectName("muted")
            self.activity_rows.addWidget(empty)
            return

        for request in requests:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 6, 0, 6)
            color, soft = theme.STATE_COLORS[request.state]
            pill = QLabel(request.state.label)
            pill.setFixedWidth(150)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setStyleSheet(
                f"background: {soft}; color: {color}; border-radius: 10px; padding: 3px 10px;"
                "font-weight: 600; font-size: 8.5pt;"
            )
            line.addWidget(pill)
            line.addSpacing(10)
            text = QLabel(logic.describe_request(request))
            text.setStyleSheet("font-weight: 600;")
            line.addWidget(text)
            detail = QLabel(
                f"{request.cfdi_count:,} CFDI" if request.cfdi_count else request.sat_message
            )
            detail.setObjectName("muted")
            line.addWidget(detail, 1)
            when = QLabel(logic.relative_day(request.created_at, now))
            when.setObjectName("muted")
            line.addWidget(when)
            self.activity_rows.addWidget(row)

    def _load_task_status(self) -> None:
        settings = self.ctx.workspace.schedule_settings()
        if settings is None:
            self.kpi_auto.set("Apagada", "Prográmela en «Descarga automática»", theme.MUTED)
            return

        self.kpi_auto.set(settings.hour, "Todos los días · consultando…")

        def done(status) -> None:
            if not status.exists:
                self.kpi_auto.set(settings.hour, "La tarea no está en Windows: vuelva a programarla", theme.RED)
                return
            now = datetime.now()
            parts = [f"Próxima: {logic.next_download(status.next_run, now)}"] if status.next_run else []
            if status.last_ok is False:
                parts.append("la última terminó con error")
            self.kpi_auto.set(settings.hour, " · ".join(parts) or "De lunes a sábado")

        run_in_background(
            scheduled_task.status,
            done,
            lambda message: self.kpi_auto.set(settings.hour, "Todos los días"),
        )


"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/pages/portal.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Descarga masiva por el portal del SAT: se entra con la contraseña CIEC
    y el captcha, y los XML del periodo se bajan uno por uno al momento.
    Lo más rápido para uno o pocos días (el servicio web tarda porque el
    SAT arma paquetes).
===============================================================================
"""

from __future__ import annotations

import time
from datetime import date, datetime

from PySide6.QtCore import QDate, QObject, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from models.enums import DownloadDirection
from core.network_folder import describe
from sat.portal_client import PortalClient, PortalUnavailable
from sat.portal_download import PortalSummary, download_period
from sat.xml_organizer import DIRECTION_FOLDER, XmlOrganizer, write_error
from ui import logic, theme
from ui.date_field import DateField
from ui.filters import FilterRow
from ui.widgets import Card, PageHeader, run_in_background

PRESETS = ("Hoy", "Ayer", "Últimos 7 días")


def _qdate(value: date) -> QDate:
    return QDate(value.year, value.month, value.day)


def _pydate(value: QDate) -> date:
    return date(value.year(), value.month(), value.day())


def describe(summary: PortalSummary, metadata: bool = False) -> str:
    if metadata:
        text = (
            f"Listo: metadata de {summary.found} CFDI ({summary.cancelled} cancelado(s)) "
            f"en {sum(1 for p in summary.metadata_files if p.suffix == '.txt')} archivo(s) "
            "de texto, cada uno con su Excel."
        )
        if summary.capped_days:
            text += " Atención: en " + ", ".join(summary.capped_days) + " el portal no dejó ver todo."
        return text
    parts = [f"{summary.new} XML nuevo(s)"]
    if summary.already:
        parts.append(f"{summary.already} ya estaban")
    if summary.cancelled:
        parts.append(f"{summary.cancelled} cancelado(s) sin XML")
    if summary.failed:
        parts.append(f"{len(summary.failed)} no se pudieron bajar")
    text = "Listo: " + ", ".join(parts) + f" (el portal mostró {summary.found})."
    if summary.capped_days:
        text += (
            " Atención: en " + ", ".join(summary.capped_days) + " hubo un segundo con 500 "
            "o más CFDI y el portal no deja ver más; use WebService para esos días."
        )
    return text


class _Progress(QObject):
    message = Signal(str)


class PortalPage(QWidget):
    def __init__(self, ctx, window, client_factory=PortalClient) -> None:
        super().__init__()
        self.ctx = ctx
        self.window = window
        self.client_factory = client_factory
        self.client = client_factory()
        self._busy = False
        self._stop = False
        self._progress = _Progress()
        self._progress.message.connect(self._log)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(22)
        layout.addWidget(
            PageHeader(
                "Descarga masiva",
                "Entra al portal del SAT con la contraseña CIEC y baja los XML al momento, "
                "sin esperar paquetes. Lo más rápido para uno o pocos días.",
            )
        )
        cards = QHBoxLayout()
        cards.setSpacing(22)
        cards.addWidget(self._access_card(), 1)
        cards.addWidget(self._period_card(), 1)
        layout.addLayout(cards)
        layout.addWidget(self._log_card(), 1)
        self._update()

    # ------------------------------------------------------------------
    # Tarjetas
    # ------------------------------------------------------------------

    def _access_card(self) -> Card:
        card = Card("Acceso al portal", "La contraseña CIEC es la del portal del SAT (no la de la e.firma).")

        self.session_label = QLabel()
        self.session_label.setWordWrap(True)
        card.body.addWidget(self.session_label)

        # En equipos de pólizas la CIEC la captura Luis una vez y queda oculta.
        self.restricted = self.ctx.profile.restricted
        saved_row = QHBoxLayout()
        self.ciec_saved = QLabel("Contraseña CIEC guardada en esta computadora.")
        self.ciec_saved.setStyleSheet(f"color: {theme.GREEN}; font-weight: 600;")
        saved_row.addWidget(self.ciec_saved, 1)
        self.change_ciec = QPushButton("Capturar otra CIEC")
        self.change_ciec.setCursor(Qt.CursorShape.PointingHandCursor)
        self.change_ciec.clicked.connect(self._show_ciec_entry)
        saved_row.addWidget(self.change_ciec)
        self.ciec_saved_box = QWidget()
        self.ciec_saved_box.setLayout(saved_row)
        saved_row.setContentsMargins(0, 0, 0, 0)
        card.body.addWidget(self.ciec_saved_box)

        self.ciec_box = QWidget()
        entry = QVBoxLayout(self.ciec_box)
        entry.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        caption = QLabel("Contraseña CIEC")
        caption.setFixedWidth(120)
        row.addWidget(caption)
        self.ciec = QLineEdit()
        self.ciec.setEchoMode(QLineEdit.EchoMode.Password)
        self.ciec.textChanged.connect(self._update)
        row.addWidget(self.ciec, 1)
        entry.addLayout(row)

        self.remember = QCheckBox("Recordarla en esta computadora (protegida con su usuario de Windows)")
        entry.addWidget(self.remember)
        card.body.addWidget(self.ciec_box)
        self._ciec_rfc = ""
        self._entering_ciec = False
        if self.restricted:
            self.remember.setChecked(True)
            self.remember.hide()

        self.captcha_image = QLabel("Presione «Mostrar captcha».")
        self.captcha_image.setObjectName("muted")
        self.captcha_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.captcha_image.setMinimumHeight(90)
        self.captcha_image.setStyleSheet(
            f"background: {theme.SLATE_SOFT}; border-radius: 8px;"
        )
        card.body.addWidget(self.captcha_image)

        row = QHBoxLayout()
        caption = QLabel("Captcha")
        caption.setFixedWidth(120)
        row.addWidget(caption)
        self.captcha = QLineEdit()
        self.captcha.setPlaceholderText("Escriba las letras de la imagen")
        self.captcha.textChanged.connect(self._update)
        self.captcha.returnPressed.connect(self._login)
        row.addWidget(self.captcha, 1)
        card.body.addLayout(row)

        row = QHBoxLayout()
        self.new_captcha = QPushButton("Mostrar captcha")
        self.new_captcha.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_captcha.clicked.connect(self._load_captcha)
        row.addWidget(self.new_captcha)
        row.addStretch()
        self.logout_button = QPushButton("Salir del portal")
        self.logout_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logout_button.clicked.connect(self._logout)
        row.addWidget(self.logout_button)
        self.login_button = QPushButton("Entrar")
        self.login_button.setObjectName("primary")
        self.login_button.setMinimumWidth(120)
        self.login_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_button.clicked.connect(self._login)
        row.addWidget(self.login_button)
        card.body.addLayout(row)
        card.body.addStretch()
        return card

    def _period_card(self) -> Card:
        hint = (
            f"XML recibidos. Se guardan en {str(self.ctx.workspace.cfdi_folder / 'Recibidos').rstrip(chr(92))}; después "
            "impórtelos en la app de pólizas con «Importar de la carpeta de descarga y actualizar»."
            if self.ctx.profile.restricted
            else "Los XML se guardan en las mismas carpetas que WebService."
        )
        card = Card("Qué bajar", hint)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.chips = QButtonGroup(self)
        for name in (*PRESETS, "Personalizado"):
            chip = QPushButton(name)
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self.chips.addButton(chip)
            row.addWidget(chip)
        self.chips.buttonClicked.connect(self._preset)
        row.addStretch()
        card.body.addLayout(row)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.start = DateField()
        self.end = DateField()
        self.start.go_next(self.end)
        for widget, label in ((self.start, "Del"), (self.end, "al")):
            widget.setMaximumDate(QDate.currentDate())
            widget.rejected.connect(lambda reason: self.window.toast.show_message(reason, "warn"))
            text = QLabel(label)
            text.setObjectName("muted")
            row.addWidget(text)
            row.addWidget(widget)
        row.addStretch()
        card.body.addLayout(row)
        self.start.dateChanged.connect(lambda value: self.end.setMinimumDate(value))
        self.start.edited.connect(self._start_edited)
        self.end.edited.connect(lambda _: self._custom())

        row = QHBoxLayout()
        row.setSpacing(18)
        self.received = QCheckBox("Recibidos")
        self.received.setChecked(True)
        self.issued = QCheckBox("Emitidos")
        self.issued.setChecked(True)
        for widget in (self.received, self.issued):
            widget.toggled.connect(self._update)
            row.addWidget(widget)
        row.addSpacing(30)
        self.xml = QRadioButton("XML")
        self.xml.setChecked(True)
        self.metadata = QRadioButton("Metadata")
        kind = QButtonGroup(self)
        kind.addButton(self.xml)
        kind.addButton(self.metadata)
        for widget in (self.xml, self.metadata):
            widget.toggled.connect(self._update)
            row.addWidget(widget)
        row.addStretch()
        card.body.addLayout(row)

        self.filters = FilterRow()
        self.filters.changed.connect(self._update)
        card.body.addWidget(self.filters)
        if self.ctx.profile.restricted:
            # Equipos de pólizas: solo XML recibidos.
            self.issued.blockSignals(True)
            self.issued.setChecked(False)
            self.issued.blockSignals(False)
            for widget in (self.received, self.issued, self.xml, self.metadata):
                widget.hide()

        self.preview = QLabel()
        self.preview.setObjectName("muted")
        self.preview.setWordWrap(True)
        card.body.addWidget(self.preview)
        card.body.addStretch()

        row = QHBoxLayout()
        row.addStretch()
        self.cancel_button = QPushButton("Detener")
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self._cancel)
        row.addWidget(self.cancel_button)
        self.download_button = QPushButton("Descargar")
        self.download_button.setObjectName("primary")
        self.download_button.setMinimumWidth(170)
        self.download_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.download_button.clicked.connect(self._download)
        row.addWidget(self.download_button)
        card.body.addLayout(row)

        first = self.chips.buttons()[0]
        first.setChecked(True)
        self._preset(first)
        return card

    def _log_card(self) -> Card:
        card = Card("Avance")
        # Lo que está haciendo ahora, siempre a la vista.
        self.current = QLabel("Sin actividad.")
        self.current.setWordWrap(True)
        self.current.setStyleSheet("font-weight: 600;")
        card.body.addWidget(self.current)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(160)
        card.body.addWidget(self.log)
        return card

    # ------------------------------------------------------------------
    # Periodo
    # ------------------------------------------------------------------

    def _preset(self, button) -> None:
        period = logic.presets(date.today()).get(button.text())
        if period is None:
            return
        self.start.setDate(_qdate(period[0]))
        self.end.setDate(_qdate(period[1]))
        self._update()

    def _start_edited(self, value: QDate) -> None:
        self.end.setDate(value)
        self._custom()

    def _custom(self) -> None:
        for chip in self.chips.buttons():
            if chip.text() == "Personalizado":
                chip.setChecked(True)
        self._update()

    def _directions(self) -> list[DownloadDirection]:
        directions = []
        if self.received.isChecked():
            directions.append(DownloadDirection.RECEIVED)
        if self.issued.isChecked():
            directions.append(DownloadDirection.ISSUED)
        return directions

    # ------------------------------------------------------------------
    # Estado de la pantalla
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        if self.client.rfc and self.client.rfc != self.ctx.rfc and not self._busy:
            # Cambió la empresa: la sesión abierta es de otra.
            self.client.logout()
            self.client = self.client_factory()
            self._clear_captcha("Cambió la empresa; presione «Mostrar captcha» para entrar.")
        if self.ctx.rfc != self._ciec_rfc:
            # Otra empresa: no debe quedar la CIEC de la anterior.
            self._ciec_rfc = self.ctx.rfc
            self._entering_ciec = False
            self.ciec.clear()
        if not self.ciec.text() and self.ctx.rfc and not self._entering_ciec:
            saved = self.ctx.workspace.credentials().ciec(self.ctx.rfc)
            if saved:
                self.ciec.setText(saved)
                self.remember.setChecked(True)
        self._update()

    def _show_ciec_entry(self) -> None:
        self._entering_ciec = True
        self.ciec.clear()
        self._update()
        self.ciec.setFocus()

    def _update(self) -> None:
        logged = self.client.logged_in and self.client.rfc == self.ctx.rfc
        if not self.ctx.rfc:
            self.session_label.setText(
                "No hay empresas configuradas en esta computadora." if self.restricted
                else "Primero agregue la empresa en «Empresas y e.firma»."
            )
            self.session_label.setStyleSheet(f"color: {theme.RED};")
        elif logged:
            self.session_label.setText(f"Sesión abierta en el portal como {self.ctx.rfc}.")
            self.session_label.setStyleSheet(f"color: {theme.GREEN}; font-weight: 600;")
        else:
            self.session_label.setText(f"Sin sesión. Empresa: {self.ctx.rfc}.")
            self.session_label.setStyleSheet(f"color: {theme.MUTED};")

        idle = not self._busy
        has_saved = bool(self.ciec.text()) and not self._entering_ciec
        self.ciec_saved_box.setVisible(self.restricted and has_saved)
        self.ciec_box.setVisible(not (self.restricted and has_saved))
        self.change_ciec.setEnabled(idle and not logged)
        self.ciec.setEnabled(idle and not logged)
        self.remember.setEnabled(idle and not logged)
        self.captcha.setEnabled(idle and not logged)
        self.new_captcha.setEnabled(idle and not logged and bool(self.ctx.rfc))
        self.login_button.setEnabled(
            idle and not logged and bool(self.ctx.rfc and self.ciec.text() and self.captcha.text().strip())
        )
        self.logout_button.setVisible(logged)
        self.logout_button.setEnabled(idle)

        start, end = _pydate(self.start.date()), _pydate(self.end.date())
        days = (end - start).days + 1
        text = f"{days} día(s)"
        if end == date.today():
            text += "; hoy se consulta hasta la hora en que presione «Descargar»"
        if days > 31:
            text += ". Para periodos largos conviene WebService."
        if self.filters.describe():
            text += "; " + self.filters.describe()
        problem = self.filters.problem()
        self.preview.setText(problem or text + ".")
        self.preview.setStyleSheet(f"color: {theme.RED};" if problem else "")
        self.download_button.setEnabled(
            idle and logged and bool(self._directions()) and not problem
        )
        self.cancel_button.setVisible(self._busy)

    def _clear_captcha(self, text: str) -> None:
        self.captcha_image.setPixmap(QPixmap())
        self.captcha_image.setText(text)
        self.captcha.clear()
        self._update()

    def _log(self, text: str) -> None:
        now = f"{datetime.now():%H:%M:%S}"
        self.log.appendPlainText(f"{now}  {text}")
        # Qt deja de seguir el texto si alguien subió la barra aunque sea un
        # renglón, y la descarga parece detenida.
        bar = self.log.verticalScrollBar()
        bar.setValue(bar.maximum())
        if not text.startswith("  "):  # los pasos de detalle van con sangría
            self.current.setText(f"{now}  {text}")
        self.ctx.status.emit(text)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.ctx.working.emit(busy)
        self._update()

    # ------------------------------------------------------------------
    # Acciones
    # ------------------------------------------------------------------

    def _load_captcha(self) -> None:
        self._set_busy(True)
        self.captcha_image.setText("Abriendo el portal del SAT…")
        client = self.client
        client.trace = self._progress.message.emit

        def done(image: bytes) -> None:
            self._set_busy(False)
            pixmap = QPixmap()
            if not pixmap.loadFromData(image):
                self._clear_captcha("No se pudo mostrar el captcha; pida otro.")
                return
            self.captcha_image.setPixmap(pixmap)
            self.captcha.clear()
            self.captcha.setFocus()
            self.new_captcha.setText("Otro captcha")

        def failed(message: str) -> None:
            self._set_busy(False)
            self._clear_captcha("No se pudo abrir el portal del SAT.")
            self.window.toast.show_message(message, "error")

        run_in_background(client.captcha, done, failed)

    def _login(self) -> None:
        if not self.login_button.isEnabled():
            return
        rfc, ciec, answer = self.ctx.rfc, self.ciec.text(), self.captcha.text()
        remember = self.remember.isChecked()
        client = self.client
        self._set_busy(True)
        self._log(f"Entrando al portal como {rfc}…")

        def work() -> None:
            client.trace = self._progress.message.emit
            client.login(rfc, ciec, answer)

        def done(_) -> None:
            credentials = self.ctx.workspace.credentials()
            self._entering_ciec = False
            if remember:
                credentials.save_ciec(rfc, ciec)
            else:
                credentials.forget_ciec(rfc)
            self._set_busy(False)
            self._clear_captcha("Sesión abierta.")
            self._log("Sesión abierta.")

        def failed(message: str) -> None:
            self._set_busy(False)
            self._log(message)
            self.window.toast.show_message(message, "error")
            self._load_captcha()  # el captcha ya se usó: se pide otro

        run_in_background(work, done, failed)

    def _logout(self) -> None:
        client = self.client
        self.client = self.client_factory()
        run_in_background(client.logout)
        self._clear_captcha("Presione «Mostrar captcha» para entrar.")
        self.new_captcha.setText("Mostrar captcha")
        self._log("Sesión cerrada.")

    def _cancel(self) -> None:
        self._stop = True
        self._log("Deteniendo al terminar lo que está en curso…")

    def _download(self) -> None:
        start, end = _pydate(self.start.date()), _pydate(self.end.date())
        directions = self._directions()
        document_type = self.filters.document_type()
        counterpart = self.filters.rfc()
        metadata = self.metadata.isChecked()
        rfc = self.ctx.rfc
        workspace = self.ctx.workspace
        client = self.client
        progress = self._progress
        if not metadata:
            message = self.ctx.folder_problem or ""
            for direction in directions:
                if message:
                    break  # un solo intento: cada falla puede bloquear la cuenta de red
                folder = workspace.cfdi_folder / DIRECTION_FOLDER[direction] / rfc
                error = write_error(folder)
                if error is not None and getattr(error, "winerror", None) in (None, 5):
                    message = (
                        f"Esta computadora no tiene permiso para guardar en {folder}. "
                        "Pida al administrador permiso de escritura en esa carpeta."
                    )
                elif error is not None:
                    message = describe(error, folder)
            if message:
                message += " No se descargó nada."
                self._log(message)
                self.window.toast.show_message(message, "error")
                return
        self._stop = False
        self._set_busy(True)
        since = time.time() - 1

        def work() -> PortalSummary:
            client.stopped = lambda: self._stop
            store = workspace.open_store()
            try:
                return download_period(
                    client,
                    store,
                    XmlOrganizer(workspace.cfdi_folder),
                    rfc,
                    start,
                    end,
                    directions,
                    progress=progress.message.emit,
                    cancelled=lambda: self._stop,
                    document_type=document_type,
                    counterpart=counterpart,
                    metadata=metadata,
                )
            except PortalUnavailable as error:
                raise PortalUnavailable(
                    f"{error} Lo que ya se bajó quedó guardado: al repetir el mismo "
                    "periodo solo se baja lo que falta."
                ) from error
            finally:
                client.stopped = lambda: False
                store.close()

        def validate(new) -> None:
            if new and not metadata and DownloadDirection.RECEIVED in directions:
                self.ctx.validate_new(rfc, since, self._log)

        def done(summary: PortalSummary) -> None:
            self._set_busy(False)
            text = describe(summary, metadata)
            if self._stop:
                text = "Detenido. " + text
            self._log(text)
            for path in summary.metadata_files:
                self._log(f"  {path}")
            for problem in summary.failed[:20]:
                self._log("  " + problem)
            self.window.toast.show_message(text, "warn" if summary.failed or summary.capped_days else "ok")
            self.ctx.data_changed.emit()
            validate(summary.new)

        def failed(message: str) -> None:
            self._set_busy(False)
            self._log(message)
            self.window.toast.show_message(message, "error")
            if not client.logged_in:
                self._clear_captcha("La sesión terminó; presione «Mostrar captcha» para entrar de nuevo.")
                self.new_captcha.setText("Mostrar captcha")
            self.ctx.data_changed.emit()  # puede haber XML nuevos antes de la falla
            validate(True)

        run_in_background(work, done, failed)

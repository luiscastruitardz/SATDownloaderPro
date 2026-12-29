"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/context.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Estado compartido por las pantallas: empresa actual, registro de
    descargas (solo lectura en la ventana) y el trabajador que habla con
    el SAT en otro hilo.
===============================================================================
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import QMetaObject, QObject, Qt, QThread, QTimer, Signal

from core.network_folder import access_problem
from core import consultation, xml_service
from core.workspace import Workspace
from ui.widgets import run_in_background
from ui.worker import DownloadWorker

COMPANY_KEY = "empresa_actual"


class AppContext(QObject):
    company_changed = Signal(str)
    data_changed = Signal()
    status = Signal(str)
    notice = Signal(str, str)
    working = Signal(bool)
    folder_checked = Signal()
    xml_validated = Signal(str)
    """Empresa con XML recién validados."""
    published = Signal()
    """Se revisó lo que consultan los equipos de pólizas."""

    # Hacia el trabajador (se entregan en su hilo).
    _submit = Signal(str, object)
    _process = Signal(str)
    _verify = Signal(str, str)
    _reset = Signal()

    def __init__(self, workspace: Workspace, auto_process: bool = True, gateway_factory=None) -> None:
        super().__init__()
        self.workspace = workspace
        self.profile = workspace.profile
        if self.profile.restricted:
            # Equipo de pólizas: las empresas del perfil, sin e.firma.
            credentials = workspace.credentials()
            for rfc, name in self.profile.companies:
                credentials.add_company(rfc, name)
        self.store = workspace.open_store()
        self.rfc = self._initial_company()
        self.folder_problem: str | None = None if self.profile.restricted else ""
        """Carpeta de red: None sin revisar, vacío si está bien, o el motivo por el que no se puede usar."""
        self._checking_folder = False
        self.published_at: datetime | None = None
        self.publish_problems: list[str] = []
        self._publishing = False

        self._thread = QThread()
        self._thread.setObjectName("sat-worker")
        self.worker = DownloadWorker(workspace, gateway_factory)
        self.worker.moveToThread(self._thread)

        self._submit.connect(self.worker.submit)
        self._process.connect(self.worker.process_due)
        self._verify.connect(self.worker.verify_now)
        self._reset.connect(self.worker.reset)

        self.worker.changed.connect(self.data_changed)
        self.worker.status.connect(self.status)
        self.worker.notice.connect(self.notice)
        self.worker.busy.connect(self.working)
        self.worker.downloaded.connect(self.validate_new)
        self._thread.start()

        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self.process_due)
        self._timer.timeout.connect(self.publish)
        if auto_process:
            self._timer.start()
            QTimer.singleShot(1500, self.process_due)
            QTimer.singleShot(3000, self.publish)

    # -- empresa ----------------------------------------------------------

    def companies(self):
        return self.workspace.credentials().list()

    def _initial_company(self) -> str:
        saved = [item.rfc for item in self.companies()]
        preferred = self.workspace.read_config().get(COMPANY_KEY, "")
        if preferred in saved:
            return preferred
        return saved[0] if saved else ""

    def check_folder(self) -> None:
        """Revisa una sola vez, en segundo plano, que se pueda entrar a la carpeta de red."""

        if self._checking_folder:
            return
        self._checking_folder = True
        self.folder_problem = None
        folder = self.workspace.cfdi_folder / "Recibidos"

        def done(problem: str) -> None:
            self._checking_folder = False
            self.folder_problem = problem
            self.folder_checked.emit()

        run_in_background(
            lambda: access_problem(folder), done,
            lambda message: done(f"No se puede entrar a la carpeta de red: {message}"),
        )

    def set_company(self, rfc: str) -> None:
        if rfc == self.rfc:
            return
        self.rfc = rfc
        config = self.workspace.read_config()
        config[COMPANY_KEY] = rfc
        self.workspace.write_config(config)
        self.company_changed.emit(rfc)
        self.process_due()

    def companies_updated(self) -> None:
        self._reset.emit()
        saved = [item.rfc for item in self.companies()]
        if self.rfc not in saved:
            self.rfc = saved[0] if saved else ""
        self.company_changed.emit(self.rfc)

    # -- trabajo con el SAT -----------------------------------------------

    def submit(self, requests: list) -> None:
        self._submit.emit(self.rfc, requests)

    def process_due(self) -> None:
        # Las solicitudes de WebService necesitan la e.firma; los equipos de
        # pólizas no la tienen ni hacen solicitudes.
        if self.rfc and not self.profile.restricted:
            self._process.emit(self.rfc)

    def verify(self, request_id: str) -> None:
        self._verify.emit(self.rfc, request_id)

    def validate_new(self, rfc: str, since: float, report: Callable[[str], None] | None = None) -> None:
        """
        Valida los XML recibidos desde esa hora y avisa el resultado. En los
        equipos de pólizas solo se actualiza «XML Descargados», sin avisos.
        """

        if self.profile.restricted:
            self.xml_validated.emit(rfc)
            return
        report = report or (lambda _: None)
        self.status.emit("Validando los XML nuevos…")

        def done(result: tuple[str, bool]) -> None:
            text, alert = result
            self.status.emit(text or "Listo")
            if text:
                report(text)
                self.notice.emit(f"{text} Véalos en «XML Descargados»." if alert else text, "warn" if alert else "ok")
            self.xml_validated.emit(rfc)

        def failed(message: str) -> None:
            text = f"Los XML se guardaron, pero no se pudieron validar: {message}"
            self.status.emit("Listo")
            report(text)
            self.notice.emit(text, "error")

        run_in_background(lambda: xml_service.news(self.workspace, rfc, since, self.status.emit), done, failed)

    def publish(self) -> None:
        """Copia en segundo plano lo que cambió, para los equipos de pólizas."""

        if self._publishing or not consultation.active(self.workspace):
            return
        self._publishing = True

        def done(problems: list[str]) -> None:
            self._publishing = False
            self.published_at, self.publish_problems = datetime.now(), problems
            self.published.emit()

        run_in_background(lambda: consultation.publish(self.workspace), done, lambda message: done([message]))

    def shutdown(self) -> None:
        if not self._thread.isRunning():
            return
        self._timer.stop()
        # Espera a que el trabajador termine lo que hace y cierre su conexión.
        QMetaObject.invokeMethod(self.worker, "close", Qt.ConnectionType.BlockingQueuedConnection)
        self._thread.quit()
        self._thread.wait(15_000)
        self.store.close()

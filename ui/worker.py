"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/worker.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Trabaja con el SAT en un hilo aparte para que la ventana nunca se
    congele: manda solicitudes, verifica cada minuto lo pendiente y
    descarga. Usa su propia conexión a la base de datos.
===============================================================================
"""

from __future__ import annotations

import time
import traceback
from dataclasses import asdict
from datetime import datetime

from PySide6.QtCore import QObject, Signal, Slot

from core.workspace import BusyError, Workspace
from models.enums import SatRequestState
from sat.download_flow import LastAttemptWarning, RequestLimitError, SatRejectedError
from sat.fiel import FielError
from sat.credential_store import CredentialError
from sat.sat_gateway import SatAuthenticationError


class DownloadWorker(QObject):
    changed = Signal()
    status = Signal(str)
    notice = Signal(str, str)  # texto, tipo (ok/warn/error/info)
    busy = Signal(bool)
    downloaded = Signal(str, float)  # empresa y hora desde la que hay XML nuevos

    def __init__(self, workspace: Workspace, gateway_factory=None) -> None:
        super().__init__()
        self.workspace = workspace
        self._gateway_factory = gateway_factory
        self._store = None
        self._flows: dict[str, object] = {}
        self._queue: list[tuple[str, object]] = []
        """Solicitudes (empresa, parámetros) que esperan turno para mandarse."""

    # -- recursos del hilo ------------------------------------------------

    def _flow(self, rfc: str):
        if self._store is None:
            self._store = self.workspace.open_store()
        if rfc not in self._flows:
            fiel = self.workspace.credentials().load(rfc)
            gateway = self._gateway_factory(fiel) if self._gateway_factory else None
            self._flows[rfc] = self.workspace.flow(self._store, fiel, gateway)
        return self._flows[rfc]

    @Slot()
    def reset(self) -> None:
        """Olvida las e.firmas cargadas (por ejemplo, al guardar una nueva)."""
        self._flows.clear()

    @Slot()
    def close(self) -> None:
        if self._store is not None:
            self._store.close()
            self._store = None
        self._flows.clear()

    # -- operaciones ------------------------------------------------------

    def _guard(self, action) -> bool:
        """Hace el trabajo si le toca el turno; False si otro lo tiene."""

        self.busy.emit(True)
        try:
            with self.workspace.lock():
                action()
        except BusyError:
            self.status.emit("La descarga automática está trabajando; se reintenta en un minuto.")
            return False
        except (CredentialError, FielError, SatAuthenticationError, SatRejectedError) as error:
            self.notice.emit(str(error), "error")
        except Exception as error:  # cualquier otra falla se informa, no tumba la app
            traceback.print_exc()
            self.notice.emit(f"Error inesperado: {error}", "error")
        finally:
            self.busy.emit(False)
            self.changed.emit()
        return True

    @staticmethod
    def _same(first, second) -> bool:
        """¿Piden lo mismo? «Hoy» cambia de hora cada vez que se presiona."""

        def key(parameters):
            values = asdict(parameters)
            values["end"] = parameters.end.date()
            return values

        return key(first) == key(second)

    @Slot(str, object)
    def submit(self, rfc: str, requests: list) -> None:
        for parameters in requests:
            # Presionar dos veces no debe gastar dos solicitudes: queda la última.
            self._queue = [
                item for item in self._queue
                if item[0] != rfc or not self._same(item[1], parameters)
            ]
            self._queue.append((rfc, parameters))

        if not self._guard(self._send_queue):
            self.notice.emit(
                f"{len(self._queue)} solicitud(es) en espera: la descarga automática está usando "
                "el SAT. Se envían solas en cuanto termine; no cierre la app.",
                "warn",
            )

    def _send_queue(self) -> None:
        while self._queue:
            rfc = self._queue[0][0]
            requests = [parameters for owner, parameters in self._queue if owner == rfc]
            # Se quitan antes de mandar: si algo falla se avisa y no se repiten solas.
            self._queue = [item for item in self._queue if item[0] != rfc]

            flow = self._flow(rfc)
            accepted, problems = 0, []
            for parameters in requests:
                try:
                    flow.request(parameters, confirm_last_attempt=True)
                    accepted += 1
                except (RequestLimitError, LastAttemptWarning, SatRejectedError, ValueError) as error:
                    problems.append(str(error))
                self.changed.emit()

            if accepted:
                self.notice.emit(
                    f"El SAT aceptó {accepted} solicitud(es). La app verifica y descarga sola.",
                    "ok",
                )
            for problem in problems:
                self.notice.emit(problem, "warn")

            self._process(flow)

    @Slot(str)
    def process_due(self, rfc: str) -> None:
        if self._queue and not self._guard(self._send_queue):
            return
        if not rfc:
            return

        def action():
            flow = self._flow(rfc)
            if flow.due_requests():
                self._process(flow)
            else:
                self._report_next(flow)

        self._guard(action)

    @Slot(str, str)
    def verify_now(self, rfc: str, request_id: str) -> None:
        def action():
            flow = self._flow(rfc)
            self.status.emit("Consultando al SAT…")
            since = time.time() - 1
            report = flow.process(request_id, manual=True)
            self._answer(self._store.get_request(request_id), report)
            if report.new_cfdis:
                self.downloaded.emit(rfc, since)
            self._report_next(flow)

        if not self._guard(action):
            self.notice.emit(
                "No se consultó: la descarga automática está usando el SAT. "
                "Intente de nuevo en un minuto.",
                "warn",
            )

    def _answer(self, request, report) -> None:
        """Lo que contestó el SAT a «Verificar ahora», aunque no haya novedad."""

        if report.new_cfdis:
            self._announce(report)
            return
        checked = request.last_check_at or datetime.now()
        text = f"Consultado a las {checked:%H:%M}: "
        if request.state in (SatRequestState.PENDING, SatRequestState.STALLED):
            if request.error_count:
                self.notice.emit(text + (request.sat_message or "el SAT no respondió."), "warn")
                return
            text += "el SAT sigue en proceso."
            if request.next_check_at:
                text += f" Siguiente consulta automática: {request.next_check_at:%H:%M}."
            self.notice.emit(text, "info")
        elif request.state is SatRequestState.DOWNLOADED:
            self.notice.emit(text + "descargada; no había XML nuevos.", "ok")
        else:
            self.notice.emit(f"{text}{request.state.label}. {request.sat_message}".strip(), "warn")

    def _process(self, flow) -> None:
        self.status.emit("Consultando al SAT…")
        since, new = time.time() - 1, 0
        try:
            for report in flow.process_due():
                new += report.new_cfdis
                self._announce(report)
                self.changed.emit()
        finally:
            if new:  # aunque falle una solicitud, lo que ya bajó se valida
                self.downloaded.emit(flow.gateway.rfc, since)
        self._report_next(flow)

    def _announce(self, report) -> None:
        if report.new_cfdis:
            self.notice.emit(
                f"Descarga lista: {report.new_cfdis} XML nuevos guardados.", "ok"
            )

    def _report_next(self, flow) -> None:
        next_at = flow.next_due_at()
        if next_at:
            self.status.emit(f"Siguiente consulta al SAT: {next_at:%H:%M}")
        else:
            self.status.emit("Sin solicitudes pendientes.")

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

import traceback

from PySide6.QtCore import QObject, Signal, Slot

from core.workspace import BusyError, Workspace
from sat.download_flow import LastAttemptWarning, RequestLimitError, SatRejectedError
from sat.fiel import FielError
from sat.credential_store import CredentialError
from sat.sat_gateway import SatAuthenticationError


class DownloadWorker(QObject):
    changed = Signal()
    status = Signal(str)
    notice = Signal(str, str)  # texto, tipo (ok/warn/error/info)
    busy = Signal(bool)

    def __init__(self, workspace: Workspace, gateway_factory=None) -> None:
        super().__init__()
        self.workspace = workspace
        self._gateway_factory = gateway_factory
        self._store = None
        self._flows: dict[str, object] = {}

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

    def _guard(self, action) -> None:
        self.busy.emit(True)
        try:
            with self.workspace.lock():
                action()
        except BusyError:
            self.status.emit("La descarga automática está trabajando; se reintenta en un minuto.")
        except (CredentialError, FielError, SatAuthenticationError, SatRejectedError) as error:
            self.notice.emit(str(error), "error")
        except Exception as error:  # cualquier otra falla se informa, no tumba la app
            traceback.print_exc()
            self.notice.emit(f"Error inesperado: {error}", "error")
        finally:
            self.busy.emit(False)
            self.changed.emit()

    @Slot(str, object)
    def submit(self, rfc: str, requests: list) -> None:
        def action():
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

        self._guard(action)

    @Slot(str)
    def process_due(self, rfc: str) -> None:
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
            report = flow.process(request_id)
            self._announce(report)
            self._report_next(flow)

        self._guard(action)

    def _process(self, flow) -> None:
        self.status.emit("Consultando al SAT…")
        for report in flow.process_due():
            self._announce(report)
            self.changed.emit()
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

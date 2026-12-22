"""
La ventana completa con un SAT simulado: se pide, se verifica y se
descarga desde el trabajador de las pantallas, y cada pantalla abre.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

from core.workspace import Workspace
from models.enums import DownloadDirection, RequestType, SatRequestState
from sat.download_response import DownloadResponse
from tests.test_download_flow import FakeGateway, accepted, cfdi, finished, in_progress, zip_of
from tests.test_sat_protocol import PASSWORD, RFC, make_test_fiel_files
from ui import logic

UUID = "670F25ED-3DF5-4C36-97ED-287CCFAFC7E4"


@unittest.skipIf(QApplication is None or sys.platform != "win32", "requiere PySide6 en Windows")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        from core import scheduled_task

        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)  # se registra primero: corre al final
        root = Path(self._temp.name)
        self.workspace = Workspace(
            database_file=root / "data" / "prueba.db",
            config_file=root / "data" / "config.json",
            credentials_file=root / "data" / "efirmas.json",
            lock_file=root / "data" / "descarga.lock",
            log_file=root / "logs" / "descarga.log",
            packages_dir=root / "paquetes",
            default_cfdi_dir=root / "DescargaMasiva",
        )
        cer, key = make_test_fiel_files()
        (root / "firma.cer").write_bytes(cer)
        (root / "firma.key").write_bytes(key)
        self.workspace.credentials().save(root / "firma.cer", root / "firma.key", PASSWORD)

        self.gateway = FakeGateway()
        self.gateway.rfc = RFC

        # Nunca consultar al Programador de tareas real desde las pruebas.
        self._status = scheduled_task.status
        scheduled_task.status = lambda: scheduled_task.TaskStatus(exists=False)

    def tearDown(self) -> None:
        from core import scheduled_task

        scheduled_task.status = self._status

    def _context(self):
        from ui.context import AppContext

        ctx = AppContext(self.workspace, auto_process=False, gateway_factory=lambda fiel: self.gateway)
        self.addCleanup(ctx.shutdown)
        return ctx

    def test_portal_progress_always_shows_the_last_message(self):
        from types import SimpleNamespace

        from ui.pages.portal import PortalPage

        page = PortalPage(self._context(), SimpleNamespace(toast=None))
        self.addCleanup(page.deleteLater)
        page.resize(900, 700)
        page.show()
        for number in range(60):
            page._log(f"renglón {number}")
        self.app.processEvents()
        bar = page.log.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)

        bar.setValue(0)  # la persona sube a leer
        page._log("Bajando emitidos del 21/12/2026: 5 de 40…")
        page._log("  GET portal → 200")
        self.app.processEvents()

        self.assertEqual(bar.value(), bar.maximum())
        self.assertIn("5 de 40", page.current.text())  # el detalle no lo tapa

    def _direct(self):
        """Contexto cuyo trabajador se usa en este hilo (más simple de probar)."""

        ctx = self._context()
        self.addCleanup(ctx.worker.close)  # corre antes que shutdown
        return ctx

    def test_request_is_checked_and_downloaded_by_the_worker(self):
        ctx = self._direct()
        self.assertEqual(ctx.rfc, RFC)

        yesterday = date.today() - timedelta(days=1)
        requests = logic.build_requests(
            RFC, yesterday, yesterday, [DownloadDirection.RECEIVED], RequestType.XML
        )
        notices = []
        ctx.worker.notice.connect(lambda text, kind: notices.append((kind, text)))

        self.gateway.request_responses.append(accepted())
        ctx.worker.submit(RFC, requests)  # en este hilo, para la prueba

        stored = ctx.store.list_requests()[0]
        self.assertEqual(stored.state, SatRequestState.PENDING)
        self.assertIn("ok", [kind for kind, _ in notices])

        package = f"{stored.request_id.upper()}_01"
        self.gateway.verify_responses.append(finished(package, count=1))
        xml = cfdi(UUID, f"{yesterday:%Y-%m-%d}T10:00:00").replace(
            b"</cfdi:Comprobante>", b"<!--" + b" " * 800 + b"--></cfdi:Comprobante>"
        )
        self.gateway.download_responses[package] = [
            DownloadResponse(
                success=True, status_code="5000", package_id=package,
                content=zip_of({f"{UUID.lower()}.xml": xml}),
            )
        ]
        ctx.store.update_request(stored.request_id, next_check_at=datetime.now() - timedelta(minutes=1))
        ctx.worker.process_due(RFC)

        stored = ctx.store.get_request(stored.request_id)
        self.assertEqual(stored.state, SatRequestState.DOWNLOADED)
        month = f"{yesterday:%Y-%m}"
        counts = logic.coverage(self.workspace.cfdi_folder, RFC, [month])
        self.assertEqual(counts[("Recibidos", month)], 1)
        self.assertFalse(self.workspace.lock_file.exists())

    def test_busy_lock_is_reported_not_raised(self):
        from PySide6.QtCore import Qt

        ctx = self._direct()
        statuses = []
        # El trabajador vive en otro hilo: sin conexión directa el aviso llega
        # después y la prueba falla de vez en cuando.
        ctx.worker.status.connect(statuses.append, Qt.ConnectionType.DirectConnection)

        with self.workspace.lock():
            ctx.worker.process_due(RFC)

        self.assertTrue(any("trabajando" in text for text in statuses))

    def test_requests_wait_for_their_turn_and_are_sent_once(self):
        from PySide6.QtCore import Qt

        ctx = self._direct()
        notices = []
        ctx.worker.notice.connect(
            lambda text, kind: notices.append((kind, text)), Qt.ConnectionType.DirectConnection
        )
        today = date.today()

        def requests(hour):
            return logic.build_requests(
                RFC, today, today, [DownloadDirection.RECEIVED], RequestType.XML,
                now=datetime.combine(today, datetime.min.time()) + timedelta(hours=hour),
            )

        with self.workspace.lock():
            ctx.worker.submit(RFC, requests(10))
            ctx.worker.submit(RFC, requests(11))  # presionó otra vez
        self.assertEqual(ctx.store.list_requests(), [])
        self.assertIn("en espera", notices[-1][1])

        self.gateway.request_responses.append(accepted())
        ctx.worker.process_due(RFC)
        self.assertEqual(len(ctx.store.list_requests()), 1)

        ctx.worker.process_due(RFC)  # no se vuelve a mandar
        self.assertEqual(len(ctx.store.list_requests()), 1)

    def test_verify_now_answers_and_does_not_delay_the_next_check(self):
        from types import SimpleNamespace

        from PySide6.QtCore import Qt

        from sat.soap_client import SatServiceError
        from ui.pages.downloads import COLUMNS, DownloadsPage

        ctx = self._direct()
        notices = []
        ctx.worker.notice.connect(
            lambda text, kind: notices.append((kind, text)), Qt.ConnectionType.DirectConnection
        )
        yesterday = date.today() - timedelta(days=1)
        self.gateway.request_responses.append(accepted())
        ctx.worker.submit(RFC, logic.build_requests(
            RFC, yesterday, yesterday, [DownloadDirection.RECEIVED], RequestType.XML
        ))
        before = ctx.store.list_requests()[0]

        self.gateway.verify_responses += [in_progress(), in_progress(), SatServiceError("sin conexión")]
        for _ in range(3):
            ctx.worker.verify_now(RFC, before.request_id)

        after = ctx.store.get_request(before.request_id)
        self.assertEqual(after.next_check_at, before.next_check_at)
        self.assertIsNotNone(after.last_check_at)
        self.assertIn("el SAT sigue en proceso", notices[-2][1])
        self.assertEqual(notices[-1][0], "warn")
        self.assertIn("sin conexión", notices[-1][1])

        page = DownloadsPage(ctx, SimpleNamespace(toast=None))
        self.addCleanup(page.deleteLater)
        page.refresh()
        shown = page.model.item(0, COLUMNS.index("Última consulta")).text()
        self.assertEqual(shown, f"hoy {after.last_check_at:%H:%M}")

        with self.workspace.lock():
            ctx.worker.verify_now(RFC, before.request_id)
        self.assertIn("No se consultó", notices[-1][1])

    def test_lock_of_a_closed_process_does_not_block(self):
        import subprocess

        from core.workspace import BusyError

        finished_process = subprocess.Popen([sys.executable, "-c", ""])
        finished_process.wait()
        lock = self.workspace.lock_file
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(str(finished_process.pid), encoding="ascii")
        self.assertFalse(self.workspace.is_busy())
        with self.workspace.lock():
            self.assertTrue(self.workspace.is_busy())
            with self.assertRaises(BusyError), self.workspace.lock():
                pass
        self.assertFalse(lock.exists())

    def test_submit_runs_in_the_worker_thread(self):
        from PySide6.QtCore import QEventLoop, QTimer

        ctx = self._context()
        threads = []
        self.gateway.request = lambda parameters: (
            threads.append(__import__("threading").current_thread().name) or accepted()
        )
        yesterday = date.today() - timedelta(days=1)
        requests = logic.build_requests(
            RFC, yesterday, yesterday, [DownloadDirection.RECEIVED], RequestType.XML
        )

        loop = QEventLoop()
        ctx.working.connect(lambda busy: None if busy else loop.quit())
        QTimer.singleShot(10_000, loop.quit)
        ctx.submit(requests)
        loop.exec()

        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], "MainThread")
        self.assertEqual(ctx.store.list_requests()[0].state, SatRequestState.PENDING)

    def test_every_page_opens(self):
        from ui.main_window import SECTIONS, MainWindow

        ctx = self._context()
        window = MainWindow(ctx)
        for index in range(len(SECTIONS)):
            window.go(index)
            self.app.processEvents()
        self.assertEqual(window.stack.currentIndex(), len(SECTIONS) - 1)
        window.close()


if __name__ == "__main__":
    unittest.main()

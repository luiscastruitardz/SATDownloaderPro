"""
La ventana completa con un SAT simulado: se pide, se verifica y se
descarga desde el trabajador de las pantallas, y cada pantalla abre.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import requests

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QThreadPool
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
        self.addCleanup(QThreadPool.globalInstance().waitForDone, 15_000)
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

        # Ni los Documentos del usuario ni las listas del SAT.
        for patch in (mock.patch("core.consultation.documents", return_value=root / "Documentos"),
                      mock.patch("reports.efos_69b.requests.get", side_effect=requests.ConnectionError)):
            patch.start()
            self.addCleanup(patch.stop)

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

    def test_vat_has_its_own_section(self):
        from types import SimpleNamespace

        from PySide6.QtWidgets import QPushButton

        from ui.main_window import SECTIONS, MainWindow

        names = [name for _, name, _ in SECTIONS]
        self.assertEqual(names[names.index("DIOT") + 1], "IVA")
        window = MainWindow(self._context())
        diot, vat = window.pages[names.index("DIOT")], window.pages[names.index("IVA")]
        self.assertFalse([button.text() for button in diot.findChildren(QPushButton) if "IVA" in button.text()])
        self.assertEqual([button.text() for button in vat.options.buttons()], ["Previo de IVA", "Validar IVA"])
        self.assertIs(vat.stack.currentWidget(), vat.preview)
        vat.options.button(1).click()
        self.assertIs(vat.stack.currentWidget(), vat.check)

        # Validar usa lo aplicado en la DIOT: con cambios sin aplicar en ese mes, avisa y no valida.
        month, vat.check.rfc = vat.check.month_key(), window.ctx.rfc or "AAA010101AAA"
        window.ctx.rfc = vat.check.rfc
        diot.sheet, diot._dirty = SimpleNamespace(rfc=vat.check.rfc, month=month), True
        vat.check._validate()
        self.assertIn("sin aplicar", vat.check.status.text())
        self.assertFalse(vat.check._loading)
        diot.sheet = SimpleNamespace(rfc=vat.check.rfc, month="2020-01")
        self.assertEqual(vat._diot_pending(month), "")

        # Otra empresa: se olvida lo calculado; la misma lo conserva.
        kept = SimpleNamespace()
        vat.check.source = kept
        vat.check.refresh()
        self.assertIs(vat.check.source, kept)
        window.ctx.rfc = "BBB010101BBB"
        vat.refresh()
        self.assertEqual((vat.check.source, vat.check.rfc, vat.preview.rfc), (None, "BBB010101BBB", "BBB010101BBB"))
        diot._dirty = False

        # El menú cabe completo en la ventana más chica.
        window.resize(window.minimumSize())
        window.show()
        self.app.processEvents()
        for button in window.nav.buttons():
            self.assertGreaterEqual(button.height(), button.sizeHint().height(), button.text())
        window.close()

    # -- XML Descargados -----------------------------------------------

    def _wait(self, ready, seconds=15):
        limit = time.monotonic() + seconds
        while not ready() and time.monotonic() < limit:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(ready(), "no terminó a tiempo")

    def _xml_page(self, count=3):
        from tests.test_xml_review import PERSON, U, invoice
        from ui.pages.xml_files import XmlFilesPage

        folder = self.workspace.cfdi_folder / "Recibidos" / RFC / "2026-11"
        folder.mkdir(parents=True)
        for index in range(1, count + 1):
            text = invoice(U[index], PERSON, key="80121600", subtotal=f"{index}00.00", vat=f"{index * 16}.00", form="99" if index == 1 else None)
            (folder / f"{U[index]}.xml").write_text(text, encoding="utf-8")
        (folder / f"{U[20]}.xml").write_text(invoice(U[20], subtotal="777.00", vat="124.32"), encoding="utf-8")
        page = XmlFilesPage(self._context(), None)
        self.addCleanup(page.deleteLater)
        page.year.addItem("2026", 2026)
        page.show()
        page.refresh()
        page.year.setCurrentIndex(page.year.findData(2026))
        self._wait(lambda: page.review is not None and not page._loading)
        return page

    def test_xml_page_filters_and_accepts(self):
        from ui.pages.xml_files import COLUMNS

        page = self._xml_page()
        self.assertEqual(COLUMNS[:5], ("Estatus", "Qué está mal", "Fecha", "Proveedor", "Total"))
        self.assertEqual(page.model.rowCount(), 3)  # abre con lo que tiene alertas
        states = [page.model.index(row, 0).data() for row in range(3)]
        self.assertEqual(sorted(states), ["Corregir", "Revisar", "Revisar"])
        page.alerts.setChecked(False)
        self.assertEqual(page.model.rowCount(), 4)
        page.search.setText("777")  # no es un dato que se busque
        page._filter()
        self.assertEqual(page.model.rowCount(), 0)
        page.search.setText("proveedor bbb")
        page._filter()
        self.assertEqual((page.model.index(0, 0).data(), page.model.index(0, 2).data()), ("OK", "jue 05/11/2026"))
        page.search.clear()
        page.review.rows[0].policy, page.review.rows[1].policy = "Sin póliza", "C 7 (nov)"
        page.alerts.setChecked(True)
        page.policy.setCurrentIndex(page.policy.findData("Sin póliza"))  # manda sobre «Solo con alertas»
        self.assertEqual(page.shown, page.review.rows[:1])
        page.policy.setCurrentIndex(page.policy.findData("Con póliza"))
        self.assertEqual(page.shown, page.review.rows[1:2])
        page.policy.setCurrentIndex(0)
        page.alerts.setChecked(False)
        page.rule.setCurrentIndex(page.rule.findData("Forma de pago errónea"))
        self.assertEqual(page.model.rowCount(), 1)
        page.table.selectRow(0)
        self.assertEqual(page.model.index(0, 1).data(), "Forma de pago errónea · Falta retención")  # en la lista, la clasificación
        self.assertIn("PUE con forma de pago 99: dice que ya está pagada", page.detail.text())  # abajo, el motivo
        self.assertIn("Fundamento: Miscelánea 2026", page.detail.text())
        row, = page._selected()
        page.rule.setCurrentIndex(0)
        page.save_accepted([row], "Venden refacciones", supplier=True)
        self.assertEqual({item.state for item in page.review.rows}, {"OK", "OK (aceptada)"})
        page.table.selectRow([item.xml.uuid for item in page.shown].index(row.xml.uuid))
        page._undo()
        self.assertEqual(sum(item.state == "Revisar" for item in page.review.rows), 2)

    def test_xml_page_sorts_by_double_click(self):
        from datetime import date
        from decimal import Decimal

        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest

        from ui.pages.xml_files import COLUMNS

        page = self._xml_page()
        page.alerts.setChecked(False)
        data = (("Zeta", 9, "F10", date(2026, 11, 3)), ("Ábaco", 100, "F9", None), ("", 20, "", date(2026, 11, 1)), ("beta", 3, "F1", date(2026, 11, 2)))
        for row, (name, total, folio, day) in zip(page.review.rows, data, strict=True):
            row.xml.issuer_name, row.xml.total, row.xml.folio, row.xml.issued = name, Decimal(total), folio, day
        header = page.table.horizontalHeader()
        shown = lambda: [int(row.xml.total) for row in page.shown]  # noqa: E731
        page._filter()
        usual = shown()

        def double_click(title: str) -> None:
            column = COLUMNS.index(title)
            header.setOffset(header.sectionPosition(column))
            QTest.mouseDClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(30, header.height() // 2))

        QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(30, header.height() // 2))
        self.assertEqual((shown(), page._selected()), (usual, []))  # un solo clic no hace nada
        double_click("Total")
        self.assertEqual(shown(), [3, 9, 20, 100])
        double_click("Total")
        self.assertEqual(shown(), [100, 20, 9, 3])
        self.assertEqual(page.model.headerData(COLUMNS.index("Total"), Qt.Orientation.Horizontal), "Total  ▼")
        double_click("Folio")
        self.assertEqual(shown(), [3, 100, 9, 20])  # F1, F9, F10 y sin folio
        double_click("Fecha")
        double_click("Fecha")
        self.assertEqual(shown(), [9, 3, 20, 100])  # sin fecha, al final aunque sea al revés
        page._filter(keep_place=True)
        self.assertEqual(shown(), [9, 3, 20, 100])  # el orden se conserva al filtrar o autorizar
        double_click("Fecha")
        self.assertEqual((shown(), page.model.order), (usual, None))

    def test_xml_page_summary_and_issued(self):
        from PySide6.QtCore import Qt

        page = self._xml_page()
        self.assertEqual([page.months.item(row).text() for row in range(page.months.count())], ["Todo el año", "Noviembre"])
        self.assertIn("4 XML: 1 OK", page.summary.text())
        self.assertIn("3 con alerta: 1 por corregir y 2 por revisar", page.summary.text())
        self.assertIsNone(page.model.index(0, 0).data(Qt.ItemDataRole.BackgroundRole))
        page.resize(1200, 900)
        self.app.processEvents()
        buttons = (page.accept_rows, page.undo, page.open_file)
        self.assertEqual([button.text() for button in buttons], ["Autorizar OK", "Quitar aceptación", "Ver archivo xml"])
        self.assertEqual(sorted(buttons, key=lambda button: button.x()), list(buttons))
        # Una sola línea: los filtros y después los botones, sin salirse de la ventana.
        self.assertGreater(page.accept_rows.x(), page.method.geometry().right())
        self.assertAlmostEqual(page.accept_rows.geometry().center().y(), page.method.geometry().center().y(), delta=2)
        self.assertLessEqual(page.open_file.geometry().right(), page.table.geometry().right())
        page.issued.setChecked(True)
        self._wait(lambda: page.review is not None and page.review.side == "Emitidos")
        self.assertEqual((page.model.rowCount(), page.alerts.isChecked()), (0, False))
        self.assertIn("segunda etapa", page.summary.text())

    def test_payroll_is_hidden_in_restricted_computers(self):
        from core.profile import Profile
        from tests.test_payroll_excel import nomina
        from tests.test_xml_review import U, invoice
        from ui.pages.xml_files import XmlFilesPage

        year = datetime.now().year
        for profile, kinds in ((Profile(), ["I", "N"]), (Profile("polizas"), ["I"])):
            ctx = self._context()
            ctx.profile = profile
            folder = ctx.workspace.cfdi_folder / "Emitidos" / RFC / f"{year}-01"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{U[1]}.xml").write_text(invoice(U[1]), encoding="utf-8")
            (folder / f"{U[2]}.xml").write_bytes(nomina(U[2]))
            page = XmlFilesPage(ctx, None)
            self.addCleanup(page.deleteLater)
            page.issued.setChecked(True)
            page.show()
            page.refresh()
            self._wait(lambda page=page: page.review is not None and page.review.side == "Emitidos")
            self.assertEqual(sorted(row.xml.kind for row in page.review.rows), kinds)

    def test_sources_are_shown_one_by_one(self):
        page = self._xml_page()
        page.review.copies = 75
        page._filter()
        lines = page.sources.text().split("<br>")
        self.assertIn("<b>Bancos:</b> sin Excel, no se revisan las reglas que necesitan la fecha de pago.", lines)
        self.assertEqual(lines[-1], "<b>Archivos repetidos:</b> 75, no se cuentan.")
        self.assertTrue(all(line.startswith("<b>") for line in lines), lines)

    def test_copies_are_set_aside_and_announced(self):
        from core.profile import Profile
        from tests.test_xml_review import U, invoice
        from ui.pages.xml_files import XmlFilesPage

        folder = self.workspace.cfdi_folder / "Recibidos" / RFC / f"{datetime.now():%Y}-01"
        folder.mkdir(parents=True)
        copy = folder / f"{U[1]} (1).xml"
        for path in (folder / f"{U[1].lower()}.xml", copy):
            path.write_text(invoice(U[1]), encoding="utf-8")
        for profile, stays in ((Profile("polizas"), True), (Profile(), False)):
            self.workspace.profile = profile
            ctx, notices = self._context(), []
            ctx.folder_problem = ""
            ctx.notice.connect(lambda text, kind, found=notices: found.append((text, kind)))
            page = XmlFilesPage(ctx, None)
            self.addCleanup(page.deleteLater)
            page.show()
            page.refresh()
            self._wait(lambda page=page: page.review is not None and not page._loading)
            self.assertEqual(copy.exists(), stays)  # los equipos de pólizas no mueven nada
            self.assertEqual([kind for _, kind in notices], [] if stays else ["warn"])
            self.assertEqual("<b>Apartados:</b> 1 copia" in page.sources.text(), not stays)

    def test_settings_shares_for_consultation(self):
        from ui.pages.settings import SettingsPage

        ctx = self._context()
        page = SettingsPage(ctx, None)
        self.addCleanup(page.deleteLater)
        page.refresh()
        self.assertEqual(page.share_button.text(), "Activar")
        self.assertIn("Sin activar", page.share_status.text())
        page.share_button.click()
        self._wait(lambda: ctx.published_at is not None)
        self.assertTrue((ctx.workspace.cfdi_folder / "Consulta").is_dir())
        self.assertIn("Actualizada el", page.share_status.text())
        self.assertEqual(page.share_button.text(), "Actualizar ahora")

    def test_new_files_are_validated_and_announced(self):
        from tests.test_xml_review import U, invoice

        ctx = self._context()
        notices, finished_ = [], []
        ctx.notice.connect(lambda text, kind: notices.append((text, kind)))
        ctx.xml_validated.connect(finished_.append)
        folder = ctx.workspace.cfdi_folder / "Recibidos" / RFC / "2026-11"
        folder.mkdir(parents=True)
        since = time.time() - 1
        (folder / f"{U[1]}.xml").write_text(invoice(U[1]), encoding="utf-8")
        (folder / f"{U[2]}.xml").write_text(invoice(U[2], form="99"), encoding="utf-8")
        ctx.worker.downloaded.emit(RFC, since)  # así avisa el WebService
        self._wait(lambda: finished_)
        self.assertEqual(notices, [("2 XML nuevos validados: 1 OK, 0 por revisar y 1 por corregir. Véalos en «XML Descargados».", "warn")])


if __name__ == "__main__":
    unittest.main()

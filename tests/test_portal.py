"""Descarga masiva por el portal del SAT (sin conectarse al SAT)."""

from __future__ import annotations

import base64
import os
import tempfile
import unittest
from unittest import mock
from datetime import date, datetime, time
from pathlib import Path

import requests

from database.download_store import DownloadStore
from models.enums import DocumentType, DownloadDirection, RequestType
from sat import portal_download
from sat import portal_client as portal
from sat.portal_client import (
    PortalClient,
    PortalLoginError,
    PortalRow,
    PortalStopped,
    PortalUnavailable,
)
from sat.portal_download import day_ranges, download_period
from sat.xml_organizer import XmlOrganizer
from tests.test_download_flow import RFC, UUID_B, cfdi

UUID_A = "11111111-2222-3333-4444-555555555555"

LOGIN_PAGE = """<html><body><form>
<input name="Ecom_User_ID"/><div id="divCaptcha"><img src="data:image/jpeg;base64,{img}"/></div>
</form></body></html>""".format(img=base64.b64encode(b"JPEGDATA").decode())

RESULTS = """<html><body><table id="ctl00_MainContent_tblResult">
<tr><th>Acciones</th><th>Folio Fiscal</th><th>RFC Emisor</th><th>Nombre o Razón Social del Emisor</th>
<th>RFC Receptor</th><th>Fecha de Emisión</th><th>Total</th><th>Efecto del Comprobante</th><th>Estado del Comprobante</th></tr>
<tr><td><span id="BtnDescarga" onclick="return AccionCfdi('RecuperaCfdi.aspx?Datos=abc','Recuperacion');"></span></td>
<td>{a}</td><td>EKU9003173C9</td><td>PROVEEDOR</td><td>{rfc}</td><td>2026-12-15T10:20:30</td><td>$116.00</td><td>Ingreso</td><td>Vigente</td></tr>
<tr><td></td><td>{b}</td><td>EKU9003173C9</td><td>PROVEEDOR</td><td>{rfc}</td><td>2026-12-15T11:00:00</td><td>$50.00</td><td>Nómina</td><td>Cancelado</td></tr>
</table></body></html>""".format(a=UUID_A, b=UUID_B, rfc=RFC)


class ParsingTests(unittest.TestCase):
    def test_captcha_comes_inside_the_login_page(self):
        self.assertEqual(portal.captcha_image(LOGIN_PAGE), b"JPEGDATA")

    def test_rows_are_read_by_column_title(self):
        rows = portal.result_rows(RESULTS)
        self.assertEqual([row.uuid for row in rows], [UUID_A, UUID_B])
        self.assertEqual(rows[0].xml_url, portal.PORTAL + "RecuperaCfdi.aspx?Datos=abc")
        self.assertEqual(rows[0].issued_at, datetime(2026, 12, 15, 10, 20, 30))
        self.assertFalse(rows[0].cancelled)
        self.assertTrue(rows[1].cancelled)
        self.assertEqual(rows[1].xml_url, "")

    def test_no_table_means_no_rows(self):
        self.assertEqual(portal.result_rows("<html>No existen registros</html>"), [])

    def test_form_inputs_behave_like_a_browser(self):
        page = """<form><input type="hidden" name="__VIEWSTATE" value="vs"/>
        <input type="submit" name="ctl00$MainContent$BtnBusqueda" value="Buscar"/>
        <input type="radio" name="r" value="1"/><input type="radio" name="r" value="2" checked/>
        <select name="s"><option value="a">A</option><option value="b" selected>B</option></select></form>"""
        self.assertEqual(
            portal.form_inputs(page, (r"^ctl00\$MainContent\$Btn.+",)),
            {"__VIEWSTATE": "vs", "r": "2", "s": "b"},
        )

    def test_ajax_values(self):
        body = "1|#||4|10|hiddenField|__VIEWSTATE|nuevo|0|hiddenField|__EVENTTARGET||"
        self.assertEqual(portal.ajax_values(body)["__VIEWSTATE"], "nuevo")

    def test_date_fields(self):
        fields = portal.received_fields(date(2026, 12, 5), time(0, 0, 0), time(12, 15, 42))
        self.assertEqual(fields["ctl00$MainContent$CldFecha$DdlDia"], "05")
        self.assertEqual(fields["ctl00$MainContent$CldFecha$DdlMes"], "12")
        self.assertEqual(fields["ctl00$MainContent$CldFecha$DdlHoraFin"], "12")
        self.assertEqual(fields["ctl00$MainContent$CldFecha$DdlSegundoFin"], "42")
        fields = portal.issued_fields(datetime(2026, 12, 5), datetime(2026, 12, 5, 23, 59, 59))
        self.assertEqual(fields["ctl00$MainContent$CldFechaFinal2$Calendario_text"], "05/12/2026")


class SplitTests(unittest.TestCase):
    def test_full_ranges_are_halved_until_under_500(self):
        calls = []

        def query(a, b):
            calls.append((a, b))
            span = (b - a).total_seconds() + 1
            rows = 600 if span > 43200 else 10
            return [PortalRow(f"{a}{i}", "", "", "", "", None, "", "", "", "") for i in range(rows)]

        start = datetime(2026, 12, 15, 0, 0, 0)
        end = datetime(2026, 12, 15, 23, 59, 59)
        rows, capped = portal.split_while_full(query, start, end)

        self.assertFalse(capped)
        self.assertEqual(len(rows), 20)
        self.assertEqual(calls[-1][1], end)

    def test_today_runs_until_now(self):
        now = datetime(2026, 12, 15, 12, 15, 42)
        ranges = day_ranges(date(2026, 12, 14), date(2026, 12, 15), now)
        self.assertEqual(ranges[0], (datetime(2026, 12, 14), datetime(2026, 12, 14, 23, 59, 59)))
        self.assertEqual(ranges[1], (datetime(2026, 12, 15), now))


class _Response:
    def __init__(self, text="", content=b""):
        self.text = text
        self.content = content or text.encode()

    def raise_for_status(self):
        pass


class _Session:
    def __init__(self, posts):
        self.cookies = type("Jar", (), {"clear": lambda self: None})()
        self.posts = posts
        self.sent = []

    def get(self, url, **_):
        if url == portal.LOGIN:
            return _Response(LOGIN_PAGE)
        return _Response(f"<html>RFC Autenticado: {RFC}</html>")

    def post(self, url, data=None, **_):
        self.sent.append((url, data))
        return _Response(self.posts.pop(0))


class LoginTests(unittest.TestCase):
    def test_wrong_captcha_is_reported(self):
        client = PortalClient(_Session([LOGIN_PAGE]))
        client.captcha()
        with self.assertRaises(PortalLoginError):
            client.login(RFC, "secreta", "abc12")
        self.assertFalse(client.logged_in)

    def test_good_login_opens_the_portal(self):
        session = _Session(["<html>ok</html>"])
        client = PortalClient(session)
        client.captcha()
        client.login(RFC.lower(), "secreta", " WZL4C1 ")
        self.assertTrue(client.logged_in)
        self.assertEqual(client.rfc, RFC)
        sent = session.sent[0][1]
        self.assertEqual(sent["Ecom_User_ID"], RFC)
        self.assertEqual(sent["userCaptcha"], "WZL4C1")


XML = b'<cfdi UUID="x"/>'
RESET = requests.ConnectionError("('Connection aborted.', ConnectionResetError(10054))")


class _Flaky:
    """Sesión que falla lo que se le pida antes de contestar."""

    def __init__(self, *answers):
        self.cookies = type("Jar", (), {"clear": lambda self: None})()
        self.answers = list(answers)
        self.calls = 0

    def get(self, url, **_):
        self.calls += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    post = get


def _http(status):
    response = requests.Response()
    response.status_code = status
    response._content = XML
    return response


class RetryTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(portal, "RETRY_PAUSES", (0, 0, 0, 0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def client(self, *answers):
        client = PortalClient(_Flaky(*answers))
        self.steps = []
        client.trace = self.steps.append
        return client

    def test_a_cut_connection_is_retried(self):
        client = self.client(RESET, requests.ConnectTimeout("x"), _http(503), _http(200))
        self.assertEqual(client.download_xml("u"), XML)
        self.assertEqual(client.session.calls, 4)
        self.assertIn("Reintento 1 de 4", self.steps[0])

    def test_gives_up_with_a_message_in_spanish(self):
        client = self.client(RESET)
        with self.assertRaises(PortalUnavailable) as caught:
            client.download_xml("u")
        self.assertEqual(client.session.calls, 5)
        self.assertIn("El portal del SAT no responde después de 5 intentos", str(caught.exception))
        self.assertNotIn("Connection", str(caught.exception))

    def test_other_errors_are_not_retried(self):
        client = self.client(_http(404))
        with self.assertRaises(requests.HTTPError):
            client.download_xml("u")
        self.assertEqual(client.session.calls, 1)

    def test_the_ciec_is_sent_only_once(self):
        client = self.client(RESET)
        with self.assertRaises(PortalUnavailable):
            client.login(RFC, "secreta", "abc12")
        self.assertEqual(client.session.calls, 1)
        self.assertNotIn("secreta", " ".join(self.steps))

    def test_stop_interrupts_the_pause(self):
        client = self.client(RESET)
        client.stopped = lambda: True
        with mock.patch.object(portal, "RETRY_PAUSES", (60,)), self.assertRaises(PortalStopped):
            client.download_xml("u")
        self.assertEqual(client.session.calls, 1)

    def test_logout_does_not_wait_or_fail(self):
        client = self.client(RESET)
        client.logged_in = True
        client.logout()
        self.assertEqual(client.session.calls, 1)
        self.assertFalse(client.logged_in)


class FakeClient:
    def __init__(self, rows):
        self.rows = rows
        self.downloads = []

    def search_day(self, direction, start, end):
        return (list(self.rows) if direction is DownloadDirection.RECEIVED else []), False

    def download_xml(self, url):
        self.downloads.append(url)
        return cfdi(UUID_A, "2026-12-15T10:20:30")


class DownloadPeriodTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.store = DownloadStore(self.root / "prueba.db")
        self.addCleanup(self.store.close)
        self.organizer = XmlOrganizer(self.root / "DescargaMasiva")
        self.rows = portal.result_rows(RESULTS)

    def run_download(self, client, **filters):
        return download_period(
            client, self.store, self.organizer, RFC,
            date(2026, 12, 15), date(2026, 12, 15),
            [DownloadDirection.RECEIVED, DownloadDirection.ISSUED],
            now=datetime(2026, 12, 15, 12, 0, 0),
            **filters,
        )

    def test_metadata_has_valid_and_cancelled_and_no_xml(self):
        client = FakeClient(self.rows)
        summary = self.run_download(client, metadata=True)

        self.assertEqual(client.downloads, [])
        self.assertEqual((summary.found, summary.cancelled), (2, 1))
        files = [path for path in summary.metadata_files if path.suffix == ".txt"]
        self.assertEqual(len(files), 1)
        excel = files[0].with_suffix(".xlsx")
        self.assertIn(excel, summary.metadata_files)
        from openpyxl import load_workbook

        book = load_workbook(excel)
        sheet = book["Metadata"]
        self.assertEqual(sheet.cell(1, 1).value, "Uuid")
        self.assertEqual(sheet.max_row, 3)  # encabezado, vigente y cancelado
        self.assertEqual(sheet.cell(2, 9).value, 116.0)
        self.assertEqual(sheet.cell(2, 7).value, datetime(2026, 12, 15, 10, 20, 30))
        self.assertEqual([sheet.cell(r, 11).value for r in (2, 3)], [1, 0])
        self.assertEqual(sheet.cell(1, 6).value, "PacCertifico")
        self.assertEqual(sheet.cell(2, 7).number_format, "dd/mm/yyyy hh:mm")
        self.assertEqual(sheet.cell(2, 9).number_format, "#,##0.00")
        book.close()
        self.assertIn("RecibidosMetadata", str(files[0]))
        lines = files[0].read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], portal_download.METADATA_HEADER)
        fields = [line.split("~") for line in lines[1:]]
        self.assertEqual([f[0] for f in fields], [UUID_A, UUID_B])
        self.assertEqual([f[10] for f in fields], ["1", "0"])  # vigente y cancelado
        self.assertEqual([f[9] for f in fields], ["I", "N"])
        self.assertEqual(fields[0][8], "116.00")

    def test_metadata_of_the_whole_period_goes_in_one_file(self):
        summary = download_period(
            FakeClient(self.rows), self.store, self.organizer, RFC,
            date(2026, 11, 29), date(2026, 12, 2), [DownloadDirection.RECEIVED],
            now=datetime(2026, 12, 16, 10, 0), metadata=True,
        )
        names = sorted(path.name for path in summary.metadata_files if path.suffix == ".txt")
        self.assertEqual(names, ["portal_2026-11-29_al_2026-12-02_100000.txt"])
        txt = [p for p in summary.metadata_files if p.suffix == ".txt"][0]
        self.assertEqual(txt.parent.name, "2026-12")  # último mes del periodo
        self.assertEqual(len(txt.read_text(encoding="utf-8").splitlines()), 1 + 8)

    def test_complete_day_is_marked_as_covered(self):
        self.run_download(FakeClient(self.rows))
        covered = self.store.covered_days(RFC, date(2026, 12, 15), date(2026, 12, 15))
        self.assertEqual(
            covered[(DownloadDirection.RECEIVED, RequestType.XML, "2026-12-15")],
            datetime(2026, 12, 15, 12, 0, 0),
        )
        # Una descarga filtrada no cuenta como día completo.
        self.store._connection.execute("DELETE FROM covered_days")
        self.run_download(FakeClient(self.rows), document_type=DocumentType.PAGO)
        self.assertEqual(self.store.covered_days(RFC, date(2026, 12, 1), date(2026, 12, 31)), {})

    def test_day_history(self):
        from ui import logic

        self.run_download(FakeClient(self.rows))
        run = self.store.start_scheduled_run(RFC, datetime(2026, 12, 15, 9, 0))
        self.store.finish_scheduled_run(run, "Completa", requested=2)

        checks = logic.day_history(
            self.store, RFC, date(2026, 12, 15), now=datetime(2026, 12, 15, 12, 30), days=3
        )
        today, yesterday = checks[0], checks[1]
        self.assertEqual(today.run, "09:00 · Completa")
        self.assertEqual(today.received, logic.COMPLETE)
        self.assertEqual(today.received_count, 1)
        self.assertEqual(today.issued, logic.COMPLETE)  # el portal no mostró emitidos
        self.assertEqual(yesterday.run, "No corrió")
        self.assertEqual(yesterday.received, logic.MISSING)

    def test_day_history_tells_what_comes_tomorrow_and_what_was_cut(self):
        from sat.schedule import ScheduleSettings
        from ui import logic

        settings = ScheduleSettings(rfcs=[RFC], kinds=[("RECIBIDOS", "XML")])

        def history(today, scheduled=settings, days=3):
            now = datetime(today.year, today.month, today.day, 12, 30)
            return logic.day_history(
                self.store, RFC, today, now=now, days=days, scheduled=scheduled
            )

        self.store.start_scheduled_run(RFC, datetime(2026, 12, 16, 8, 35))
        self.store.start_scheduled_run(RFC, datetime(2026, 12, 17, 8, 35))

        thursday, wednesday, _ = history(date(2026, 12, 17))
        self.assertEqual(thursday.received, logic.TOMORROW)
        self.assertEqual(thursday.issued, logic.MISSING)  # emitidos no está programado
        self.assertEqual(thursday.run, "08:35 · Corriendo")
        self.assertEqual(wednesday.run, "08:35 · Interrumpida")
        self.assertIs(wednesday.run_ok, False)
        self.assertEqual(wednesday.received, logic.MISSING)

        # Sin descarga programada nadie lo va a bajar mañana.
        self.assertEqual(history(date(2026, 12, 17), None)[0].received, logic.MISSING)

        # Sábado: el domingo no descarga, así que llega el lunes.
        self.assertEqual(history(date(2026, 12, 19))[0].received, logic.MONDAY)

        sunday, saturday, friday = history(date(2026, 12, 20))
        self.assertEqual((sunday.received, saturday.received), (logic.TOMORROW, logic.TOMORROW))
        self.assertEqual(sunday.run, "Domingo, no descarga")
        self.assertEqual(friday.received, logic.MISSING)

        # Windows anuncia el domingo; la app, el lunes.
        self.assertEqual(
            logic.next_download(datetime(2026, 12, 20, 8, 35), datetime(2026, 12, 20, 7, 0)), "mañana 08:35"
        )

    def test_runs_before_the_table_come_from_the_log(self):
        from ui import logic

        log = (
            "===== Descarga programada 14/12/2026 09:00 =====\n\n== CLA240930JS9 ==\n"
            "Diaria: aceptada\n\nTerminado: no quedan solicitudes pendientes.\n\n"
            "===== Descarga programada 15/12/2026 09:00 =====\n\n== CIG170717P5A ==\nx\n"
        )
        self.assertEqual(logic.log_runs(log, RFC), {"2026-12-14": ("09:00", True)})
        checks = logic.day_history(
            self.store, RFC, date(2026, 12, 15), now=datetime(2026, 12, 15, 12, 30), days=2, log_text=log
        )
        self.assertEqual(checks[1].run, "09:00 · Completa (bitácora)")
        self.assertEqual(checks[0].run, "No corrió")

    def test_webservice_metadata_is_one_request_and_xml_is_split_by_month(self):
        from ui import logic

        args = ("CLA240930JS9", date(2026, 1, 1), date(2026, 12, 16), [DownloadDirection.RECEIVED])
        now = datetime(2026, 12, 16, 12, 0)
        metadata = logic.build_requests(*args, RequestType.METADATA, now=now)
        self.assertEqual(len(metadata), 1)
        self.assertEqual(metadata[0].start, datetime(2026, 1, 1))
        self.assertEqual(metadata[0].end, now)
        self.assertEqual(len(logic.build_requests(*args, RequestType.XML, now=now)), 12)

    def test_filter_by_type(self):
        summary = self.run_download(FakeClient(self.rows), document_type=DocumentType.NOMINA)
        self.assertEqual((summary.found, summary.new, summary.cancelled), (1, 0, 1))
        summary = self.run_download(FakeClient(self.rows), document_type=DocumentType.INGRESO)
        self.assertEqual((summary.found, summary.new), (1, 1))

    def test_filter_by_counterpart_rfc(self):
        client = FakeClient(self.rows)
        summary = self.run_download(client, counterpart="AAA010101AAA")
        self.assertEqual((summary.found, client.downloads), (0, []))
        summary = self.run_download(FakeClient(self.rows), counterpart="eku9003173c9")
        self.assertEqual(summary.found, 2)

    def test_xml_saved_in_the_usual_folder_and_cancelled_counted(self):
        client = FakeClient(self.rows)
        summary = self.run_download(client)

        self.assertEqual((summary.found, summary.new, summary.cancelled), (2, 1, 1))
        target = self.root / "DescargaMasiva" / "Recibidos" / RFC / "2026-12" / f"{UUID_A.lower()}.xml"
        self.assertTrue(target.exists())
        self.assertEqual(self.store.count_cfdi(RFC), 1)

    def _three_rows(self):
        from dataclasses import replace

        ids = [UUID_A, UUID_A.replace("1111", "2222"), UUID_A.replace("1111", "3333")]
        return [replace(self.rows[0], uuid=uuid, xml_url=uuid) for uuid in ids]

    def test_one_unanswered_xml_does_not_stop_the_rest(self):
        rows = self._three_rows()
        client = FakeClient(rows)

        def download(url):
            client.downloads.append(url)
            if url == rows[0].uuid:
                raise PortalUnavailable("no responde")
            return cfdi(url, "2026-12-15T10:20:30")

        client.download_xml = download
        summary = self.run_download(client)
        self.assertEqual((summary.new, len(summary.failed)), (2, 1))
        covered = self.store.covered_days(RFC, date(2026, 12, 15), date(2026, 12, 15))
        self.assertNotIn((DownloadDirection.RECEIVED, RequestType.XML, "2026-12-15"), covered)

    def test_two_unanswered_in_a_row_end_the_download_and_keep_what_was_saved(self):
        rows = self._three_rows()
        client = FakeClient(rows)

        def download(url):
            client.downloads.append(url)
            if url != rows[0].uuid:
                raise PortalUnavailable("no responde")
            return cfdi(url, "2026-12-15T10:20:30")

        client.download_xml = download
        with self.assertRaises(PortalUnavailable):
            self.run_download(client)
        self.assertEqual(self.store.count_cfdi(RFC), 1)
        self.assertEqual(self.store.covered_days(RFC, date(2026, 12, 15), date(2026, 12, 15)), {})

    def test_stopping_during_a_retry_returns_the_summary(self):
        client = FakeClient(self.rows)

        def stopped(*_):
            raise PortalStopped("Detenido.")

        client.search_day = stopped
        summary = self.run_download(client)
        self.assertEqual((summary.found, summary.failed), (0, []))

    def test_second_run_does_not_download_again(self):
        self.run_download(FakeClient(self.rows))
        client = FakeClient(self.rows)
        summary = self.run_download(client)
        self.assertEqual(client.downloads, [])
        self.assertEqual((summary.new, summary.already), (0, 1))


@unittest.skipUnless(os.name == "nt", "la CIEC se protege con Windows")
class CiecTests(unittest.TestCase):
    def test_ciec_is_saved_protected(self):
        from sat.credential_store import CredentialStore

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "efirmas.json"
            path.write_text('{"%s": {"cer": "a", "key": "b"}}' % RFC, encoding="utf-8")
            store = CredentialStore(path)
            store.save_ciec(RFC, "MiClave123")
            self.assertNotIn("MiClave123", path.read_text(encoding="utf-8"))
            self.assertEqual(store.ciec(RFC), "MiClave123")
            store.forget_ciec(RFC)
            self.assertEqual(store.ciec(RFC), "")


if __name__ == "__main__":
    unittest.main()

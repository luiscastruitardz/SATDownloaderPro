"""
Recorre scripts/descarga.py con una e.firma falsa y un SAT simulado.
Usa carpeta y base de datos temporales.
"""

from __future__ import annotations

import importlib.util
import io
import itertools
import sys
import unittest
from datetime import date, datetime, timedelta
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import requests

from sat import endpoints
from sat.soap_client import SoapClient
from shared.constants import Constants
from shared.paths import Paths
from tests.test_prueba_sat_script import fake_sat
from tests.test_sat_protocol import PASSWORD, RFC, make_test_fiel_files

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "descarga.py"


def load_script():
    spec = importlib.util.spec_from_file_location("descarga", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_sat_xml(counter):
    """Como fake_sat, pero acepta XML y da un IdSolicitud distinto cada vez."""

    state = {"current": "REQ-0"}

    def post(url, envelope, headers=None, timeout=30):
        if url == endpoints.REQUEST_URL:
            state["current"] = f"REQ-{next(counter)}"
            envelope = envelope.replace('TipoSolicitud="CFDI"', 'TipoSolicitud="Metadata"')
            return fake_sat(url, envelope, headers, timeout).replace(
                "REQ-123", state["current"]
            )

        response = fake_sat(url, envelope, headers, timeout)
        return response.replace(
            "3B946E26-48E2-49D9-8153-262D40CC745B_01", f"{state['current']}_01"
        )

    return post


class TestDescargaScript(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.folder = Path(self.temp.name)

        cer, key = make_test_fiel_files()
        self.cer = self.folder / "firma.cer"
        self.key = self.folder / "firma.key"
        self.cer.write_bytes(cer)
        self.key.write_bytes(key)

        self.script = load_script()
        self.script.DEFAULT_FOLDER = self.folder / "DescargaMasiva"
        self.script.PACKAGES_FOLDER = self.folder / "paquetes"
        self.script.CREDENTIALS_FILE = self.folder / "efirmas.json"
        self.script.LOCK_FILE = self.folder / "descarga.lock"
        self.script.LOG_FILE = self.folder / "logs" / "programada.log"

        patches = [
            mock.patch.object(Paths, "DATABASE_FILE", self.folder / "prueba.db"),
            mock.patch.object(Paths, "CONFIG_FILE", self.folder / "config.json"),
            # Sin espera entre consultas para que la prueba sea inmediata.
            mock.patch.object(Constants, "CHECK_INTERVALS_MINUTES", (0,)),
            mock.patch.object(self.script.clock, "sleep"),
            # La validación no debe tocar los Documentos del usuario ni bajar las listas del SAT.
            mock.patch("core.consultation.documents", return_value=self.folder / "Documentos"),
            mock.patch("reports.efos_69b.requests.get", side_effect=requests.ConnectionError),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, *args: str, sat=fake_sat) -> tuple[int, str]:
        output = io.StringIO()

        with (
            mock.patch("getpass.getpass", return_value=PASSWORD),
            mock.patch.object(SoapClient, "post", side_effect=sat),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            code = self.script.main(
                ["--cer", str(self.cer), "--key", str(self.key), *args]
            )

        return code, output.getvalue()

    def test_folder_is_remembered(self) -> None:
        target = self.folder / "elcfdi" / "DescargaMasiva"
        code, output = self.run_script("carpeta", f' "{target}" ')

        self.assertEqual(code, 0, output)
        self.assertTrue(target.is_dir())
        self.assertEqual(self.script.cfdi_folder(), target)

    def test_request_waits_downloads_and_sorts(self) -> None:
        code, output = self.run_script(
            "solicitar", "--desde", "07/12/2026", "--hasta", "11/12/2026",
            "--metadata", "--esperar",
        )

        self.assertEqual(code, 0, output)
        self.assertIn("REQ-123", output)
        self.assertIn("Descargada", output)
        self.assertIn("no quedan solicitudes pendientes", output)
        self.assertNotIn("TOKEN-SECRETO", output)

        metadata = (
            self.folder / "DescargaMasiva" / "RecibidosMetadata" / RFC / "2026-12"
            / "3B946E26-48E2-49D9-8153-262D40CC745B_01.txt"
        )
        self.assertTrue(metadata.is_file())

        code, output = self.run_script("estado")
        self.assertEqual(code, 0, output)
        self.assertIn("Descargada", output)
        self.assertIn("07/12/2026-11/12/2026", output)

    def test_repeated_request_asks_for_confirmation(self) -> None:
        args = ("solicitar", "--desde", "07/12/2026", "--metadata")

        self.assertEqual(self.run_script(*args)[0], 0)

        code, output = self.run_script(*args)
        self.assertEqual(code, 2, output)
        self.assertIn("--confirmar", output)

    def test_nothing_pending(self) -> None:
        code, output = self.run_script("procesar")
        self.assertEqual(code, 0, output)
        self.assertIn("No hay solicitudes pendientes", output)



@unittest.skipUnless(sys.platform == "win32", "La contraseña se protege con Windows")
class TestDescargaProgramada(TestDescargaScript):
    def setUp(self) -> None:
        super().setUp()
        self.registered: list[str] = []
        patch = mock.patch.object(
            self.script, "_powershell", side_effect=self.registered.append
        )
        patch.start()
        self.addCleanup(patch.stop)

    def save_fiel(self) -> None:
        code, output = self.run_script("guardar-efirma")
        self.assertEqual(code, 0, output)

    def test_saved_fiel_is_encrypted_and_used_without_password(self) -> None:
        self.save_fiel()

        stored = self.script.CREDENTIALS_FILE.read_text(encoding="utf-8")
        self.assertIn(RFC, stored)
        self.assertNotIn(PASSWORD, stored)

        with mock.patch("getpass.getpass", side_effect=AssertionError("no debe pedirla")):
            output = io.StringIO()
            with (
                mock.patch.object(SoapClient, "post", side_effect=fake_sat),
                redirect_stdout(output),
            ):
                code = self.script.main(["solicitar", "--desde", "07/12/2026", "--metadata"])
        self.assertEqual(code, 0, output.getvalue())
        self.assertIn("guardada", output.getvalue())

    def test_programar_requires_saved_fiel(self) -> None:
        code, output = self.run_script("programar")
        self.assertEqual(code, 1)
        self.assertIn("guardar-efirma", output)
        self.assertEqual(self.registered, [])

    def test_programar_registers_daily_task(self) -> None:
        self.save_fiel()
        code, output = self.run_script("programar")

        self.assertEqual(code, 0, output)
        self.assertIn("09:00", output)
        command = self.registered[0]
        self.assertIn("-Daily -At '09:00'", command)
        self.assertIn("-StartWhenAvailable", command)
        self.assertIn("programada", command)
        self.assertEqual(self.script._schedule_settings().rfcs, [RFC])

        code, output = self.run_script("desprogramar")
        self.assertEqual(code, 0, output)
        self.assertIn("Unregister-ScheduledTask", self.registered[1])
        self.assertIsNone(self.script._schedule_settings())

    def test_scheduled_run_requests_downloads_and_logs(self) -> None:
        self.save_fiel()
        self.run_script("programar")

        counter = itertools.count(1)
        output = io.StringIO()
        with (
            mock.patch.object(SoapClient, "post", side_effect=fake_sat_xml(counter)),
            mock.patch.object(self.script, "date") as fake_date,
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            fake_date.today.return_value = date(2026, 12, 15)
            code = self.script.main(["programada"])

        self.assertEqual(code, 0, output.getvalue())
        log = self.script.LOG_FILE.read_text(encoding="utf-8")
        self.assertIn("Diaria 12/12 a 14/12: aceptada", log)
        self.assertIn("Repaso mensual 11/2026: aceptada", log)
        self.assertIn("no quedan solicitudes pendientes", log)
        self.assertNotIn("no se pudieron validar", log)
        self.assertFalse(self.script.LOCK_FILE.exists())

        # Una segunda corrida el mismo día no repite solicitudes.
        output = io.StringIO()
        with (
            mock.patch.object(SoapClient, "post", side_effect=fake_sat_xml(counter)),
            mock.patch.object(self.script, "date") as fake_date,
            redirect_stdout(output),
        ):
            fake_date.today.return_value = date(2026, 12, 15)
            self.script.main(["programada"])

        log = self.script.LOG_FILE.read_text(encoding="utf-8")
        self.assertEqual(log.count("ya se había pedido, se omite"), 2)

        # Cada corrida queda registrada por empresa para validarla después.
        with self.script._open_store() as store:
            rows = store._connection.execute(
                "SELECT result, requested, skipped FROM scheduled_runs WHERE rfc = ? ORDER BY run_id",
                (RFC,),
            ).fetchall()
        self.assertEqual([tuple(row) for row in rows], [("Completa", 2, 0), ("Completa", 0, 2)])

    def run_scheduled(self, today: date, sat) -> str:
        """Corre la descarga programada como si fuera ese día; devuelve lo nuevo de la bitácora."""

        before = self.script.LOG_FILE.read_text(encoding="utf-8") if self.script.LOG_FILE.exists() else ""
        output = io.StringIO()
        with (
            mock.patch.object(SoapClient, "post", side_effect=sat),
            mock.patch.object(self.script, "date") as fake_date,
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            fake_date.today.return_value = today
            code = self.script.main(["programada"])
        self.assertEqual(code, 0, output.getvalue())
        return self.script.LOG_FILE.read_text(encoding="utf-8")[len(before):]

    def test_a_period_used_up_in_the_sat_is_not_asked_again(self) -> None:
        self.save_fiel()
        self.run_script("programar")
        normal = fake_sat_xml(itertools.count(1))
        asked = []

        def sat(url, envelope, headers=None, timeout=30):
            response = normal(url, envelope, headers, timeout)
            if url == endpoints.REQUEST_URL and "2026-11-01T00:00:00" in envelope:
                asked.append(url)
                self.assertIn('CodEstatus="5000"', response)
                return response.replace('CodEstatus="5000"', 'CodEstatus="5002"')
            return response

        self.assertIn("5002", self.run_scheduled(date(2026, 12, 15), sat))
        log = self.run_scheduled(date(2026, 12, 16), sat)

        self.assertEqual(len(asked), 1)
        self.assertIn("Repaso mensual 11/2026: agotado en el SAT, se omite", log)
        with self.script._open_store() as store:
            rows = store._connection.execute(
                "SELECT result FROM scheduled_runs ORDER BY run_id"
            ).fetchall()
        self.assertEqual([row[0] for row in rows], ["Con avisos", "Completa"])

    def test_sunday_does_not_download_and_monday_covers_the_weekend(self) -> None:
        self.save_fiel()
        self.run_script("programar", "--dias", "2")
        sat = fake_sat_xml(itertools.count(1))

        self.run_scheduled(date(2026, 12, 19), sat)
        never = mock.Mock(side_effect=AssertionError("no debe hablar con el SAT"))
        log = self.run_scheduled(date(2026, 12, 20), never)
        self.assertIn("domingo", log)
        self.assertIn("Diaria 18/12 a 20/12: aceptada", self.run_scheduled(date(2026, 12, 21), sat))

    def test_the_turn_is_free_while_waiting_for_the_sat(self) -> None:
        self.save_fiel()
        self.run_script("programar")
        during_sleep = []
        self.script.clock.sleep.side_effect = lambda _: during_sleep.append(
            self.script.LOCK_FILE.exists()
        )
        flow = mock.Mock()
        flow.process_due.return_value = []
        flow.next_due_at.side_effect = [datetime.now() + timedelta(hours=1), None]

        self.script._wait([flow], quiet=True)

        self.assertEqual(during_sleep, [False])

    def test_the_run_waits_if_the_window_has_the_turn(self) -> None:
        window = self.script._Lock()
        window.__enter__()
        self.script.clock.sleep.side_effect = lambda _: window.__exit__()
        flow = mock.Mock()
        flow.process_due.return_value = []
        flow.next_due_at.return_value = None

        self.script._wait([flow], quiet=True)

        flow.process_due.assert_called_once()
        self.assertFalse(self.script.LOCK_FILE.exists())

    def test_programar_uses_every_saved_company_by_default(self) -> None:
        self.save_fiel()
        code, output = self.run_script("programar")
        self.assertEqual(code, 0, output)
        self.assertIn(f"Empresa    : {RFC}", output)

        code, output = self.run_script("programar", "--empresas", f"{RFC},CIG170717P5A")
        self.assertEqual(code, 1)
        self.assertIn("CIG170717P5A", output)

    def test_company_without_efirma_does_not_stop_the_others(self) -> None:
        self.save_fiel()
        config = self.script._read_config()
        config[self.script.SCHEDULE_KEY] = {
            "rfcs": ["CIG170717P5A", RFC], "hora": "09:00", "dias_atras": 3,
            "dia_repaso": 5, "tipos": ["RECIBIDOS:XML"],
        }
        self.script._write_config(config)

        output = io.StringIO()
        with (
            mock.patch.object(SoapClient, "post", side_effect=fake_sat_xml(itertools.count(1))),
            mock.patch.object(self.script, "date") as fake_date,
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            fake_date.today.return_value = date(2026, 12, 15)
            code = self.script.main(["programada"])

        self.assertEqual(code, 0, output.getvalue())
        log = self.script.LOG_FILE.read_text(encoding="utf-8")
        self.assertIn("== CIG170717P5A ==", log)
        self.assertIn("No se puede usar la e.firma de CIG170717P5A", log)
        self.assertIn(f"== {RFC} ==", log)
        self.assertIn("Diaria 12/12 a 14/12: aceptada", log)
        self.assertIn("no quedan solicitudes pendientes", log)


if __name__ == "__main__":
    unittest.main()

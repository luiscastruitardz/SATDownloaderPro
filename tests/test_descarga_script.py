"""
Recorre scripts/descarga.py con una e.firma falsa y un SAT simulado.
Usa carpeta y base de datos temporales.
"""

from __future__ import annotations

import importlib.util
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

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

        patches = [
            mock.patch.object(Paths, "DATABASE_FILE", self.folder / "prueba.db"),
            mock.patch.object(Paths, "CONFIG_FILE", self.folder / "config.json"),
            # Sin espera entre consultas para que la prueba sea inmediata.
            mock.patch.object(Constants, "CHECK_INTERVALS_MINUTES", (0,)),
            mock.patch.object(self.script.clock, "sleep"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, *args: str) -> tuple[int, str]:
        output = io.StringIO()

        with (
            mock.patch("getpass.getpass", return_value=PASSWORD),
            mock.patch.object(SoapClient, "post", side_effect=fake_sat),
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
            self.folder / "DescargaMasiva" / "Metadata" / RFC / "Recibidos"
            / "2026-12-07_a_2026-12-11_3B946E26-48E2-49D9-8153-262D40CC745B_01.txt"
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


if __name__ == "__main__":
    unittest.main()

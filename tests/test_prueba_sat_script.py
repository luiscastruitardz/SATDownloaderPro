"""
===============================================================================
SAT Downloader Pro
Archivo    : tests/test_prueba_sat_script.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Recorre scripts/prueba_sat.py completo con una e.firma falsa y un SAT
    simulado (no hay conexión real).
===============================================================================
"""

from __future__ import annotations

import base64
import importlib.util
import io
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from sat import endpoints
from sat.soap_client import SoapClient
from tests.test_sat_protocol import PASSWORD, RFC, make_test_fiel_files

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "prueba_sat.py"


def load_script():
    spec = importlib.util.spec_from_file_location("prueba_sat", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def zip_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("metadata.txt", "Uuid~RfcEmisor\n")
    return buffer.getvalue()


def fake_sat(url: str, envelope: str, headers=None, timeout: int = 30) -> str:
    envelope_start = (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
    )

    if url == endpoints.AUTH_URL:
        return (
            envelope_start
            + '<s:Body><AutenticaResponse xmlns="http://DescargaMasivaTerceros.gob.mx">'
            "<AutenticaResult>TOKEN-SECRETO</AutenticaResult>"
            "</AutenticaResponse></s:Body></s:Envelope>"
        )

    assert headers["Authorization"] == 'WRAP access_token="TOKEN-SECRETO"'

    if url == endpoints.REQUEST_URL:
        assert "SolicitaDescargaRecibidos" in envelope
        assert 'TipoSolicitud="Metadata"' in envelope
        return (
            envelope_start
            + '<s:Body><SolicitaDescargaRecibidosResponse '
            'xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
            '<SolicitaDescargaRecibidosResult IdSolicitud="REQ-123" '
            'CodEstatus="5000" Mensaje="Solicitud Aceptada"/>'
            "</SolicitaDescargaRecibidosResponse></s:Body></s:Envelope>"
        )

    if url == endpoints.VERIFY_URL:
        return (
            envelope_start
            + '<s:Body><VerificaSolicitudDescargaResponse '
            'xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
            '<VerificaSolicitudDescargaResult CodEstatus="5000" '
            'EstadoSolicitud="3" CodigoEstadoSolicitud="5000" NumeroCFDIs="1" '
            'Mensaje="Solicitud Aceptada"><IdsPaquetes>3B946E26-48E2-49D9-8153-262D40CC745B_01</IdsPaquetes>'
            "</VerificaSolicitudDescargaResult>"
            "</VerificaSolicitudDescargaResponse></s:Body></s:Envelope>"
        )

    if url == endpoints.DOWNLOAD_URL:
        content = base64.b64encode(zip_bytes()).decode("ascii")
        return (
            envelope_start
            + '<s:Header><h:respuesta CodEstatus="5000" Mensaje="Solicitud Aceptada" '
            'xmlns:h="http://DescargaMasivaTerceros.sat.gob.mx"/></s:Header>'
            '<s:Body><RespuestaDescargaMasivaTercerosSalida '
            'xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
            f"<Paquete>{content}</Paquete>"
            "</RespuestaDescargaMasivaTercerosSalida></s:Body></s:Envelope>"
        )

    raise AssertionError(f"URL inesperada: {url}")


class TestPruebaSatScript(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        folder = Path(self.temp.name)
        cer, key = make_test_fiel_files()
        self.cer = folder / "firma.cer"
        self.key = folder / "firma.key"
        self.cer.write_bytes(cer)
        self.key.write_bytes(key)

        self.script = load_script()
        self.script.OUTPUT = folder / "salida"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, *args: str, password: str = PASSWORD) -> tuple[int, str]:
        output = io.StringIO()

        with (
            mock.patch("getpass.getpass", return_value=password),
            mock.patch.object(SoapClient, "post", side_effect=fake_sat),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            code = self.script.main(
                ["--cer", str(self.cer), "--key", str(self.key), *args]
            )

        return code, output.getvalue()

    def test_full_flow(self) -> None:
        code, output = self.run_script("autenticar")
        self.assertEqual(code, 0, output)
        self.assertIn(RFC, output)
        self.assertNotIn("TOKEN-SECRETO", output)

        code, output = self.run_script("solicitar", "--desde", "01/12/2026")
        self.assertEqual(code, 0, output)
        self.assertIn("REQ-123", output)

        code, output = self.run_script("verificar", "\u200b3b946e26-48e2-49d9-8153-262d40cc745b ")
        self.assertEqual(code, 0, output)
        self.assertIn("Terminada", output)
        self.assertIn("3B946E26-48E2-49D9-8153-262D40CC745B_01", output)

        code, output = self.run_script("descargar", "3B946E26-48E2-49D9-8153-262D40CC745B_01")
        self.assertEqual(code, 0, output)
        self.assertIn("metadata.txt", output)
        self.assertTrue((self.script.OUTPUT / "3B946E26-48E2-49D9-8153-262D40CC745B_01.zip").is_file())

        for saved in self.script.OUTPUT.glob("*.xml"):
            self.assertNotIn("TOKEN-SECRETO", saved.read_text(encoding="utf-8"))

    def test_paths_with_spaces(self) -> None:
        output = io.StringIO()

        with (
            mock.patch("getpass.getpass", return_value=PASSWORD),
            mock.patch.object(SoapClient, "post", side_effect=fake_sat),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            code = self.script.main(
                ["--cer", f" {self.cer} ", "--key", f' "{self.key}"', "autenticar"]
            )

        self.assertEqual(code, 0, output.getvalue())

    def test_missing_file_does_not_ask_password(self) -> None:
        with mock.patch("getpass.getpass") as ask, redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            code = self.script.main(
                ["--cer", "no-existe.cer", "--key", str(self.key), "autenticar"]
            )

        self.assertEqual(code, 1)
        ask.assert_not_called()

    def test_verify_sat_error_is_explained(self) -> None:
        def sat_404(url, envelope, headers=None, timeout=30):
            if url == endpoints.VERIFY_URL:
                return (
                    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
                    '<s:Body><VerificaSolicitudDescargaResponse '
                    'xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
                    '<VerificaSolicitudDescargaResult CodEstatus="404" '
                    'EstadoSolicitud="0" NumeroCFDIs="0" Mensaje="Error no controlado."/>'
                    "</VerificaSolicitudDescargaResponse></s:Body></s:Envelope>"
                )
            return fake_sat(url, envelope, headers, timeout)

        output = io.StringIO()

        with (
            mock.patch("getpass.getpass", return_value=PASSWORD),
            mock.patch.object(SoapClient, "post", side_effect=sat_404),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            code = self.script.main(
                ["--cer", str(self.cer), "--key", str(self.key), "verificar", "0190f0d5-d0c8-4740-be65-e22b1081e5c4"]
            )

        self.assertEqual(code, 0)
        self.assertIn("vuelva a verificar", output.getvalue())
        self.assertNotIn("Desconocido", output.getvalue())

    def test_invalid_id_is_rejected(self) -> None:
        code, output = self.run_script("verificar", "0190f0d5-d0c8")

        self.assertEqual(code, 1)
        self.assertIn("formato inválido", output)

    def test_invisible_characters_are_removed(self) -> None:
        code, output = self.run_script(
            "verificar", "\u200b3b946e26-48e2-49d9-8153-262d40cc745b "
        )

        self.assertEqual(code, 0, output)
        self.assertIn("se limpiaron", output)
        self.assertIn("IdSolicitud: 3b946e26-48e2-49d9-8153-262d40cc745b", output)

    def test_wrong_password(self) -> None:
        code, output = self.run_script("autenticar", password="mala")

        self.assertEqual(code, 1)
        self.assertIn("contraseña", output)


if __name__ == "__main__":
    unittest.main()

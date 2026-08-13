"""
===============================================================================
SAT Downloader Pro
Archivo    : tests/test_sat_flow.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sat.download_manager import DownloadManager
from sat.download_response import DownloadResponseParser
from sat.request_response import RequestResponseParser
from sat.verify_response import VerifyResponseParser


class TestRequestResponseParser(unittest.TestCase):
    """Pruebas del parser de respuesta de solicitud."""

    def test_successful_request(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5000</CodEstatus>"
            "<Mensaje>Solicitud Aceptada</Mensaje>"
            "<IdSolicitud>REQ-0001</IdSolicitud>"
            "</Response>"
        )

        result = RequestResponseParser().parse(xml)

        self.assertTrue(result.success)
        self.assertEqual(result.status_code, "5000")
        self.assertEqual(result.message, "Solicitud Aceptada")
        self.assertEqual(result.request_id, "REQ-0001")

    def test_failed_request(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5001</CodEstatus>"
            "<Mensaje>Solicitud duplicada</Mensaje>"
            "</Response>"
        )

        result = RequestResponseParser().parse(xml)

        self.assertFalse(result.success)
        self.assertEqual(result.status_code, "5001")
        self.assertEqual(result.message, "Solicitud duplicada")


class TestVerifyResponseParser(unittest.TestCase):
    """Pruebas del parser de verificación."""

    def test_completed_request(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5000</CodEstatus>"
            "<Mensaje>Solicitud exitosa</Mensaje>"
            "<EstadoSolicitud>3</EstadoSolicitud>"
            "<CodigoEstadoSolicitud>5000</CodigoEstadoSolicitud>"
            "<NumeroCFDIs>25</NumeroCFDIs>"
            "<IdsPaquetes>PKG-001</IdsPaquetes>"
            "<IdsPaquetes>PKG-002</IdsPaquetes>"
            "</Response>"
        )

        result = VerifyResponseParser().parse(xml)

        self.assertTrue(result.success)
        self.assertEqual(result.status_code, "5000")
        self.assertEqual(result.request_status, "3")
        self.assertEqual(result.request_status_code, "5000")
        self.assertEqual(result.number_of_cfdis, 25)
        self.assertEqual(
            result.packages,
            ("PKG-001", "PKG-002"),
        )


class TestDownloadResponseParser(unittest.TestCase):
    """Pruebas del parser de descarga."""

    def test_successful_download(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5000</CodEstatus>"
            "<Mensaje>Descarga exitosa</Mensaje>"
            "<Paquete>SG9sYSBTQVQ=</Paquete>"
            "</Response>"
        )

        result = DownloadResponseParser().parse(
            xml,
            "PKG-001",
        )

        self.assertTrue(result.success)
        self.assertEqual(result.status_code, "5000")
        self.assertEqual(result.message, "Descarga exitosa")
        self.assertEqual(result.package_id, "PKG-001")
        self.assertEqual(result.content, b"Hola SAT")

    def test_download_without_content(self) -> None:
        xml = (
            "<Response>"
            "<CodEstatus>5000</CodEstatus>"
            "<Mensaje>Sin contenido</Mensaje>"
            "</Response>"
        )

        result = DownloadResponseParser().parse(
            xml,
            "PKG-EMPTY",
        )

        self.assertFalse(result.success)
        self.assertEqual(result.status_code, "5000")
        self.assertEqual(result.content, b"")


class TestDownloadManager(unittest.TestCase):
    """Pruebas de persistencia de paquetes."""

    def test_write_content(self) -> None:
        from shared.paths import Paths

        with TemporaryDirectory() as temp_dir:
            original_downloads = Paths.DOWNLOADS

            try:
                Paths.DOWNLOADS = Path(temp_dir)

                manager = DownloadManager()

                result = manager.download(
                    "PKG-001",
                    b"Hola SAT",
                )

                self.assertEqual(
                    result.package_id,
                    "PKG-001",
                )
                self.assertTrue(
                    result.downloaded
                )
                self.assertTrue(
                    result.file_path.exists()
                )
                self.assertEqual(
                    result.file_path.read_bytes(),
                    b"Hola SAT",
                )

            finally:
                Paths.DOWNLOADS = original_downloads

if __name__ == "__main__":
    unittest.main()
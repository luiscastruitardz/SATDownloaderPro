"""
===============================================================================
SAT Downloader Pro
Archivo    : tests/test_xml_validator.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sat.xml_validator import XmlValidator


class TestXmlValidator(unittest.TestCase):
    """Pruebas para validación básica de archivos XML."""

    def test_valid_xml_is_accepted(self) -> None:
        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "CFDI-001.xml"

            xml_path.write_text(
                "<?xml version=\"1.0\"?>"
                "<Comprobante>"
                "<Emisor/>"
                "<Receptor/>"
                "</Comprobante>",
                encoding="utf-8",
            )

            result = XmlValidator().validate(
                xml_path
            )

            self.assertIsNone(
                result
            )

    def test_missing_xml_is_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "CFDI-NOT-FOUND.xml"

            with self.assertRaisesRegex(
                RuntimeError,
                "El archivo XML no existe",
            ):
                XmlValidator().validate(
                    xml_path
                )

    def test_empty_xml_is_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "CFDI-EMPTY.xml"

            xml_path.write_text(
                "",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "El archivo XML está vacío",
            ):
                XmlValidator().validate(
                    xml_path
                )

    def test_malformed_xml_is_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "CFDI-INVALID.xml"

            xml_path.write_text(
                "<Comprobante>"
                "<Emisor>"
                "</Comprobante>",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "El archivo XML no es válido",
            ):
                XmlValidator().validate(
                    xml_path
                )


if __name__ == "__main__":
    unittest.main()
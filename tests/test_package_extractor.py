"""
===============================================================================
SAT Downloader Pro
Archivo    : tests/test_package_extractor.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from sat.package_extractor import PackageExtractor
from shared.constants import Constants
from shared.paths import Paths


class TestPackageExtractor(unittest.TestCase):
    """Pruebas para extracción de XML desde paquetes SAT."""

    def test_extracts_xml_files_from_package(self) -> None:
        package_id = "PKG-EXTRACT-001"

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            downloads = root / "downloads"
            xml_directory = root / "xml"

            downloads.mkdir()
            xml_directory.mkdir()

            zip_path = (
                downloads
                / f"{package_id}{Constants.ZIP_EXTENSION}"
            )

            with ZipFile(zip_path, "w") as archive:
                archive.writestr(
                    "CFDI-001.xml",
                    "<Comprobante>001</Comprobante>",
                )
                archive.writestr(
                    "CFDI-002.xml",
                    "<Comprobante>002</Comprobante>",
                )

            original_downloads = Paths.DOWNLOADS
            original_xml = Paths.XML

            try:
                Paths.DOWNLOADS = downloads
                Paths.XML = xml_directory

                result = PackageExtractor().extract(
                    package_id
                )

                self.assertEqual(
                    len(result),
                    2,
                )

                self.assertTrue(
                    all(
                        path.suffix.lower()
                        == Constants.XML_EXTENSION
                        for path in result
                    )
                )

                self.assertTrue(
                    (xml_directory / package_id / "CFDI-001.xml").exists()
                )

                self.assertTrue(
                    (xml_directory / package_id / "CFDI-002.xml").exists()
                )

            finally:
                Paths.DOWNLOADS = original_downloads
                Paths.XML = original_xml

    def test_ignores_non_xml_files(self) -> None:
        package_id = "PKG-EXTRACT-002"

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            downloads = root / "downloads"
            xml_directory = root / "xml"

            downloads.mkdir()
            xml_directory.mkdir()

            zip_path = (
                downloads
                / f"{package_id}{Constants.ZIP_EXTENSION}"
            )

            with ZipFile(zip_path, "w") as archive:
                archive.writestr(
                    "CFDI-001.xml",
                    "<Comprobante>001</Comprobante>",
                )
                archive.writestr(
                    "README.txt",
                    "Archivo auxiliar",
                )

            original_downloads = Paths.DOWNLOADS
            original_xml = Paths.XML

            try:
                Paths.DOWNLOADS = downloads
                Paths.XML = xml_directory

                result = PackageExtractor().extract(
                    package_id
                )

                self.assertEqual(
                    len(result),
                    1,
                )

                self.assertEqual(
                    result[0].name,
                    "CFDI-001.xml",
                )

            finally:
                Paths.DOWNLOADS = original_downloads
                Paths.XML = original_xml

    def test_missing_package_is_rejected(self) -> None:
        package_id = "PKG-EXTRACT-NOT-FOUND"

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            downloads = root / "downloads"
            xml_directory = root / "xml"

            downloads.mkdir()
            xml_directory.mkdir()

            original_downloads = Paths.DOWNLOADS
            original_xml = Paths.XML

            try:
                Paths.DOWNLOADS = downloads
                Paths.XML = xml_directory

                with self.assertRaisesRegex(
                    RuntimeError,
                    "El paquete SAT no existe",
                ):
                    PackageExtractor().extract(
                        package_id
                    )

            finally:
                Paths.DOWNLOADS = original_downloads
                Paths.XML = original_xml

    def test_invalid_zip_is_rejected(self) -> None:
        package_id = "PKG-EXTRACT-INVALID"

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            downloads = root / "downloads"
            xml_directory = root / "xml"

            downloads.mkdir()
            xml_directory.mkdir()

            zip_path = (
                downloads
                / f"{package_id}{Constants.ZIP_EXTENSION}"
            )

            zip_path.write_text(
                "Esto no es un ZIP.",
                encoding="utf-8",
            )

            original_downloads = Paths.DOWNLOADS
            original_xml = Paths.XML

            try:
                Paths.DOWNLOADS = downloads
                Paths.XML = xml_directory

                with self.assertRaisesRegex(
                    RuntimeError,
                    "El paquete SAT no es un ZIP válido",
                ):
                    PackageExtractor().extract(
                        package_id
                    )

            finally:
                Paths.DOWNLOADS = original_downloads
                Paths.XML = original_xml

    def test_extracts_xml_from_subdirectories(self) -> None:
        package_id = "PKG-EXTRACT-003"

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            downloads = root / "downloads"
            xml_directory = root / "xml"

            downloads.mkdir()
            xml_directory.mkdir()

            zip_path = (
                downloads
                / f"{package_id}{Constants.ZIP_EXTENSION}"
            )

            with ZipFile(zip_path, "w") as archive:
                archive.writestr(
                    "carpeta/CFDI-001.xml",
                    "<Comprobante>001</Comprobante>",
                )
                archive.writestr(
                    "otra_carpeta/CFDI-002.xml",
                    "<Comprobante>002</Comprobante>",
                )
                archive.writestr(
                    "CFDI-003.xml",
                    "<Comprobante>003</Comprobante>",
                )

            original_downloads = Paths.DOWNLOADS
            original_xml = Paths.XML

            try:
                Paths.DOWNLOADS = downloads
                Paths.XML = xml_directory

                result = PackageExtractor().extract(
                    package_id
                )

                self.assertEqual(
                    len(result),
                    3,
                )

                filenames = {
                    path.name
                    for path in result
                }

                self.assertEqual(
                    filenames,
                    {
                        "CFDI-001.xml",
                        "CFDI-002.xml",
                        "CFDI-003.xml",
                    },
                )

                self.assertTrue(
                    (
                        xml_directory
                        / package_id
                        / "CFDI-001.xml"
                    ).exists()
                )

                self.assertTrue(
                    (
                        xml_directory
                        / package_id
                        / "CFDI-002.xml"
                    ).exists()
                )

                self.assertTrue(
                    (
                        xml_directory
                        / package_id
                        / "CFDI-003.xml"
                    ).exists()
                )

            finally:
                Paths.DOWNLOADS = original_downloads
                Paths.XML = original_xml

if __name__ == "__main__":
    unittest.main()
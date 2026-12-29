"""Emitidos y copias guardados por error en Recibidos."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

from core import stray_files
from reports import xml_review
from tests.test_vat_preview import CLIENT, issued
from tests.test_xml_review import RFC, U, invoice


class StrayFilesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def write(self, side: str, name: str, text: str, month: str = "2026-11") -> Path:
        path = self.base / side / RFC / month / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def load(self, tidy=True):
        cache = xml_review.Cache(self.base / "v.db")
        clean = (lambda files: stray_files.tidy(self.base, RFC, files)) if tidy else None
        return xml_review.load(self.base, RFC, "Recibidos", 2026, cache, xml_review.Accepted(self.base / "notas"), tidy=clean)

    def names(self, folder: str = "Recibidos") -> list[str]:
        return sorted(path.relative_to(self.base / folder).as_posix() for path in (self.base / folder).rglob("*.xml"))

    def test_moves_issued_and_copies_and_reports_them(self):
        good = self.write("Recibidos", f"{U[1].lower()}.xml", invoice(U[1]))
        self.write("Recibidos", f"{U[1]} (1).xml", invoice(U[1]) + "\n")  # otro programa: cambian los espacios
        self.write("Recibidos", f"{U[1]} (2).xml", invoice(U[1]))
        sale = issued(invoice(U[2], CLIENT))
        self.write("Emitidos", f"{U[2].lower()}.xml", sale)
        self.write("Recibidos", "Factura_CL851.xml", sale)
        self.write("Recibidos", f"{U[3]}.xml", invoice(U[3]))  # solo está aquí: se queda

        self.load(tidy=False)
        self.assertEqual(len(self.names()), 5)  # sin pedirlo no se mueve nada
        with mock.patch.object(stray_files, "file_owner", return_value="polizasxml"):
            review = self.load()
        self.assertEqual(review.moved, "1 emitido y 2 copias que guardó polizasxml en Recibidos")
        self.assertTrue(review.notes[0].startswith("Apartados: 1 emitido y 2 copias"))
        self.assertEqual((len(review.rows), review.copies), (2, 0))
        self.assertTrue(good.is_file())
        self.assertEqual(len(self.names()), 2)
        self.assertEqual(len(self.names("Emitidos")), 1)
        self.assertEqual(len(self.names("Apartados/Recibidos")), 3)
        listed = load_workbook(next((self.base / "Apartados").glob("*.xlsx"))).active
        self.assertEqual((listed.max_row, listed["B2"].value), (4, "polizasxml"))
        again = self.load()
        self.assertEqual((again.moved, len(again.rows)), ("", 2))

        # El mismo nombre otra vez no encima al que ya estaba apartado.
        self.write("Recibidos", "Factura_CL851.xml", sale)
        self.load()
        self.assertEqual(len(self.names("Apartados/Recibidos")), 4)

    def test_what_has_no_original_stays(self):
        self.write("Recibidos", "Factura.xml", issued(invoice(U[2], CLIENT)))
        review = self.load()
        self.assertEqual((review.moved, len(self.names())), ("", 1))
        self.assertIn("Emitidos sin original: 1", review.notes[0])

    def test_different_or_other_month_is_not_a_copy(self):
        self.write("Recibidos", f"{U[1].lower()}.xml", invoice(U[1]))
        self.write("Recibidos", f"{U[1]} (1).xml", invoice(U[1]).replace(' Total="', ' Total="9', 1))
        self.write("Recibidos", f"{U[1]}.xml", invoice(U[1]), month="2026-10")  # así las deja otro programa
        review = self.load()
        self.assertEqual((review.moved, len(self.names())), ("", 3))
        self.assertIn("no es igual a su original", review.notes[0])
        self.assertFalse((self.base / "Apartados").exists())

    def test_file_in_use_is_left_for_the_next_time(self):
        self.write("Recibidos", f"{U[1].lower()}.xml", invoice(U[1]))
        self.write("Recibidos", f"{U[1]} (1).xml", invoice(U[1]))
        with mock.patch.object(stray_files.os, "rename", side_effect=PermissionError(13, "en uso")):
            review = self.load()
        self.assertEqual((review.moved, len(self.names()), len(review.rows)), ("", 2, 1))
        self.assertIn("se intenta en la siguiente validación", review.notes[0])
        self.assertTrue(self.load().moved.startswith("1 copia"))

    @unittest.skipUnless(os.name == "nt", "solo Windows")
    def test_owner(self):
        self.assertTrue(stray_files.file_owner(self.write("Recibidos", "a.xml", "x")))
        self.assertEqual(stray_files.file_owner(self.base / "no existe.xml"), "")


if __name__ == "__main__":
    unittest.main()

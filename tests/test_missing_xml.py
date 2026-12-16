"""XML faltantes contra la metadata."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

from reports import missing_xml

HEADER = "Uuid~RfcEmisor~NombreEmisor~RfcReceptor~NombreReceptor~PacCertifico~FechaEmision~FechaCertificacionSat~Monto~EfectoComprobante~Estatus~FechaCancelacion"
RFC = "CLA240930JS9"
U = ["AAAAAAAA-0000-0000-0000-00000000000" + str(n) for n in range(6)]


def line(uuid, fecha, estatus="1"):
    return f"{uuid}~EKU9003173C9~EMISOR~{RFC}~CIGSA~PAC~{fecha}~{fecha}~100.50~I~{estatus}~"


class MissingXmlTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)

    def metadata(self, name, lines, direction="Recibidos", age=0):
        path = self.base / f"{direction}Metadata" / RFC / "2026-12" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\r\n".join([HEADER, *lines]) + "\r\n", encoding="utf-8")
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))

    def xml(self, name, uuid, month="2026-12", direction="Recibidos", sub=""):
        folder = self.base / direction / RFC / month / sub
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(
            f'<cfdi:Comprobante xmlns:cfdi="x"><tfd:TimbreFiscalDigital xmlns:tfd="y" UUID="{uuid}"/></cfdi:Comprobante>',
            encoding="utf-8",
        )

    def test_missing_valid_and_cancelled(self):
        self.metadata("old.txt", [line(U[0], "2026-12-01T10:00:00", "1")], age=100)
        self.metadata("new.txt", [
            line(U[0], "2026-12-01T10:00:00", "0"),   # la más reciente manda: cancelado
            line(U[1], "2026-12-02T10:00:00"),
            line(U[2], "2026-12-03T10:00:00"),
            line(U[3], "2026-11-30T10:00:00"),        # fuera del periodo
        ])
        self.xml(f"{U[1]}.xml", U[1])
        self.xml("file_0001.xml", U[2])              # copia con otro nombre: cuenta por el timbre
        self.xml("x.xml", U[4], sub="Error")          # en Error: no cuenta
        self.xml(f"{U[5]}.xml", U[5])                 # no está en la metadata

        received, issued = missing_xml.check_missing(self.base, RFC, date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(received.metadata_files, 2)
        self.assertEqual(received.in_metadata, 3)
        self.assertEqual(received.downloaded, 2)
        self.assertEqual([row["Uuid"] for row in received.missing], [U[0]])
        self.assertEqual(len(received.missing_cancelled), 1)
        self.assertEqual(received.missing_valid, [])
        self.assertEqual([p.name for p in received.without_metadata], [f"{U[5]}.xml"])
        self.assertEqual(issued.metadata_files, 0)

    def test_month_summary(self):
        self.metadata("m.txt", [
            line(U[0], "2026-03-02T10:00:00"),
            line(U[1], "2026-03-05T10:00:00").replace("~I~", "~N~"),
            line(U[2], "2026-03-06T10:00:00", "0"),
            line(U[3], "2026-04-01T10:00:00").replace("~I~", "~P~"),
        ], direction="Emitidos")
        self.metadata("r.txt", [line(U[4], "2026-03-09T10:00:00")])
        results = missing_xml.check_missing(self.base, RFC, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(missing_xml.month_summary(results), [
            ["Marzo 2026", "Recibidos", 1, 0, 0, 0, 0, 1, 100.5, 0],
            ["Marzo 2026", "Emitidos", 1, 0, 1, 0, 0, 2, 201.0, 1],
            ["Abril 2026", "Emitidos", 0, 0, 0, 1, 0, 1, 100.5, 0],
        ])

    def test_month_checks_without_cancelled(self):
        self.metadata("r.txt", [
            line(U[0], "2026-03-02T10:00:00"),
            line(U[1], "2026-03-05T10:00:00"),
            line(U[2], "2026-03-06T10:00:00", "0"),   # cancelado: no cuenta
            line(U[3], "2026-04-01T10:00:00"),
        ])
        self.xml(f"{U[0]}.xml", U[0], month="2026-03")
        self.xml(f"{U[3]}.xml", U[3], month="2026-04")
        checks = missing_xml.month_checks(self.base, RFC, ["2026-03", "2026-04", "2026-05"])
        self.assertEqual((checks[("Recibidos", "2026-03")].valid, checks[("Recibidos", "2026-03")].missing), (2, 1))
        self.assertEqual(checks[("Recibidos", "2026-04")].missing, 0)
        self.assertNotIn(("Recibidos", "2026-05"), checks)
        self.assertNotIn(("Emitidos", "2026-03"), checks)

    def test_excel(self):
        self.metadata("m.txt", [line(U[1], "2026-12-02T10:00:00")], direction="Emitidos")
        results = missing_xml.check_missing(self.base, RFC, date(2026, 12, 1), date(2026, 12, 31))
        output = missing_xml.write_excel(results, self.base / "out.xlsx")
        book = load_workbook(output)
        self.assertEqual(book.sheetnames, ["Resumen", "Faltantes por mes", "Faltan Recibidos", "Faltan Emitidos"])
        months = book["Faltantes por mes"]
        self.assertEqual([c.value for c in months[2]], ["Diciembre 2026", "Emitidos", 1, 0, 0, 0, 0, 1, 100.5, 0])
        self.assertEqual(months["H3"].value, "=SUBTOTAL(109,H2:H2)")
        sheet = book["Faltan Emitidos"]
        self.assertEqual(sheet["A2"].value, U[1])
        self.assertEqual(sheet["G2"].value, 100.5)
        self.assertEqual(sheet["K2"].value, "Vigente")
        self.assertEqual(book["Resumen"]["G3"].value, 1)
        book.close()


if __name__ == "__main__":
    unittest.main()

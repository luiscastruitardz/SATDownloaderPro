"""Cruce contra las listas 69-B y 69-B Bis."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import requests
from openpyxl import load_workbook

from reports import efos_69b

LIST_69B = (
    '"Información actualizada al 30 de noviembre de 2026; los listados a que se hace mención",,,,,,,,,,,,,,,\r\n'
    '"Listado completo de contribuyentes (Artículo 69-B del CFF)",,,,,,,,,,,,,,,\r\n'
    "No,RFC,Nombre del Contribuyente,Situación del contribuyente,"
    "Número y fecha de oficio global de presunción SAT,Publicación página SAT presuntos,"
    "Número y fecha de oficio global de presunción DOF,Publicación DOF presuntos,"
    "Número y fecha de oficio global de contribuyentes que desvirtuaron SAT,Publicación página SAT desvirtuados,"
    "Número y fecha de oficio global de contribuyentes que desvirtuaron DOF,Publicación DOF desvirtuados,"
    "Número y fecha de oficio global de definitivos SAT,Publicación página SAT definitivos,"
    "Número y fecha de oficio global de definitivos DOF,Publicación DOF definitivos\r\n"
    '1,AAA010101AA1,"FACTURERA, S.A. DE C.V.",Definitivo,o1,01/02/2026,o1,15/02/2026,,,,,o2,01/06/2026,o2,20/06/2026\r\n'
    "2,BBB010101BB2,PRESUNTA SA,Presunto,o3,01/03/2026,o3,10/03/2026,,,,,,,,\r\n"
    "3,CIG170717P5A,COMEDORES,Desvirtuado,o4,01/01/2025,o4,05/01/2025,o5,01/03/2025,o5,05/03/2025,,,,\r\n"
).encode("latin-1")

LIST_BIS = (
    "Información actualizada al 09 de octubre de 2026,,,,,,,\r\n"
    "Listado completo de contribuyentes (Artículo 69-B Bis del CFF),,,,,,,\r\n"
    "No.,RFC,Nombre del Contribuyente,Situación del contribuyente,"
    "Número y fecha de oficio global definitivo SAT,Publicación página SAT definitivo,"
    "Número y fecha de oficio global definitivo DOF,Publicación DOF definitivo\r\n"
    "1,AAA010101AA1,FACTURERA,Sentencia Favorable,o9,25/01/2024,o9,05/07/2024\r\n"
).encode("latin-1")


def cfdi(uuid: str, issuer: str, fecha: str, total: str = "1160.00", moneda: str = "MXN", tc: str = "") -> bytes:
    rate = f' TipoCambio="{tc}"' if tc else ""
    body = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" '
        f'Version="4.0" Fecha="{fecha}" Total="{total}" Moneda="{moneda}"{rate} TipoDeComprobante="I">'
        f'<cfdi:Emisor Rfc="{issuer}" Nombre="PROVEEDOR {issuer}" RegimenFiscal="601"/>'
        f'<cfdi:Receptor Rfc="CLA240930JS9" Nombre="CIGSA LAGUNA"/>'
        f'<cfdi:Complemento><tfd:TimbreFiscalDigital xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" '
        f'UUID="{uuid}"/></cfdi:Complemento></cfdi:Comprobante>'
    )
    return (body + " " * 700).encode("utf-8")  # tamaño de un CFDI real


class EfosTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        self.lists = [efos_69b.parse_list(LIST_69B, "69-B"), efos_69b.parse_list(LIST_BIS, "69-B Bis")]

    def xml(self, name: str, content: bytes, month: str = "2026-05", rfc: str = "CLA240930JS9", sub: str = ""):
        folder = self.base / "Recibidos" / rfc / month / sub
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)

    def test_parse_list(self):
        listed = self.lists[0]
        self.assertEqual(listed.updated, "30 de noviembre de 2026")
        self.assertEqual(listed.rows["AAA010101AA1"].name, "FACTURERA, S.A. DE C.V.")
        self.assertEqual(listed.rows["AAA010101AA1"].status, "Definitivo")
        self.assertEqual(listed.rows["AAA010101AA1"].published("presunto"), "15/02/2026")
        self.assertEqual(listed.rows["AAA010101AA1"].published("definitivo"), "20/06/2026")
        self.assertEqual(self.lists[1].rows["AAA010101AA1"].published("definitivo"), "05/07/2024")

    def test_check_companies_and_suppliers(self):
        self.xml("u1.xml", cfdi("U1", "AAA010101AA1", "2026-01-10T10:00:00"))
        self.xml("u2.xml", cfdi("U2", "AAA010101AA1", "2026-03-01T10:00:00", total="100", moneda="USD", tc="18.5"))
        self.xml("u3.xml", cfdi("U3", "BBB010101BB2", "2026-05-01T10:00:00"))
        self.xml("u4.xml", cfdi("U4", "CCC010101CC3", "2026-05-02T10:00:00"))
        self.xml("u5.xml", cfdi("U5", "CCC010101CC3", "2025-12-31T10:00:00"), month="2025-12")  # fuera del periodo
        self.xml("u6.xml", cfdi("U4", "CCC010101CC3", "2026-05-02T10:00:00"))                    # copia del mismo folio
        self.xml("e.xml", cfdi("U9", "BBB010101BB2", "2026-05-01T10:00:00"), sub="Error")      # en Error: no cuenta
        self.xml("tiny.xml", b"<x/>")                                                            # marca de DM4

        result = efos_69b.check(
            self.base, [("CLA240930JS9", "CIGSA LAGUNA"), ("CIG170717P5A", "COMEDORES")],
            date(2026, 1, 1), date(2026, 12, 31), self.lists,
        )
        self.assertEqual([listed for _r, _n, listed in result.companies][0], [])
        self.assertEqual(result.companies[1][2][0].status, "Desvirtuado")

        by_rfc = {s.rfc: s for s in result.suppliers}
        self.assertEqual(set(by_rfc), {"AAA010101AA1", "BBB010101BB2", "CCC010101CC3"})
        factura = by_rfc["AAA010101AA1"]
        self.assertEqual(factura.worst, "Definitivo")
        self.assertEqual(factura.status, "Definitivo (69-B) / Sentencia Favorable (69-B Bis)")
        self.assertEqual(factura.total_mxn, 1160.0 + 1850.0)
        self.assertEqual(factura.after_presumption(), 1)  # solo el CFDI del 01/03, después del 15/02
        self.assertEqual(len(by_rfc["CCC010101CC3"].invoices), 1)
        self.assertEqual(by_rfc["CCC010101CC3"].status, efos_69b.NONE)
        self.assertEqual([s.rfc for s in result.flagged], ["AAA010101AA1", "BBB010101BB2"])

        output = efos_69b.write_excel(result, date(2026, 1, 1), date(2026, 12, 31), self.base / "out.xlsx")
        book = load_workbook(output)
        self.assertEqual(
            book.sheetnames,
            ["Resumen", "Proveedores en lista", "CFDI de proveedores en lista", "Proveedores revisados"],
        )
        sheet = book["Proveedores en lista"]
        self.assertEqual(sheet["B2"].value, "AAA010101AA1")
        self.assertEqual(sheet["D2"].value, "Definitivo")
        self.assertEqual(sheet["G2"].value, "20/06/2026")
        self.assertEqual(book["CFDI de proveedores en lista"].max_row, 4)
        self.assertEqual(book["Proveedores revisados"].max_row, 4)
        book.close()

    def test_load_lists_downloads_and_falls_back_to_copy(self):
        def ok(url, timeout):
            response = mock.Mock(content=LIST_69B if "AGAFF" in url else LIST_BIS)
            response.raise_for_status.return_value = None
            return response

        folder = self.base / "Listas SAT"
        with mock.patch.object(efos_69b.requests, "get", side_effect=ok):
            lists, notes = efos_69b.load_lists(folder)
        self.assertEqual(notes, [])
        self.assertTrue(all(item.downloaded for item in lists))
        self.assertTrue((folder / "Listado_completo_69-B.csv").exists())

        with mock.patch.object(efos_69b.requests, "get", side_effect=requests.ConnectionError("x")):
            lists, notes = efos_69b.load_lists(folder)
        self.assertFalse(any(item.downloaded for item in lists))
        self.assertEqual(len(lists[0].rows), 3)
        self.assertEqual(len(notes), 4)

        with mock.patch.object(efos_69b.requests, "get", side_effect=requests.ConnectionError("x")):
            with self.assertRaises(ValueError):
                efos_69b.load_lists(self.base / "vacía")


if __name__ == "__main__":
    unittest.main()

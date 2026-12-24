"""Retención de ISR del 1.25% a proveedores personas físicas RESICO."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from openpyxl import load_workbook

from reports import diot, resico
from tests.test_diot import RFC, U, complement, invoice

PERSON, OTHER, FARMER, COMPANY = "CAHC721020H90", "CAHC721020H91", "CAHC721020H92", "BBB010101BBB"


class ResicoTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        resico_ = {"regime": "626"}
        self.write(U[1], invoice(U[1], PERSON, "2026-11-05", isr="12.50", **resico_))
        self.write(U[2], invoice(U[2], PERSON, "2026-11-06", **resico_))  # sin retención
        self.write(U[3], invoice(U[3], PERSON, "2026-11-07", isr="100.00", ret_vat="106.67", **resico_))  # 10%
        self.write(U[4], invoice(U[4], PERSON, "2026-11-08", isr="13.40", **resico_))  # menos de $1
        self.write(U[5], invoice(U[5], PERSON, "2026-11-09", isr="12.50", regime="612"))  # otro régimen
        self.write(U[6], invoice(U[6], COMPANY, "2026-11-10", **resico_))  # persona moral: no se retiene
        self.write(U[7], invoice(U[7], OTHER, "2026-11-11", regime="612", isr="100.00"))  # no es RESICO
        exempt = invoice(U[8], FARMER, "2026-11-12", vat="0.00", rate="0.000000", **resico_)
        self.write(U[8], exempt.replace("<cfdi:Concepto ", '<cfdi:Concepto Descripcion="Supuesto de exención del artículo 113-E, noveno párrafo" '))
        self.write(U[9], invoice(U[9], FARMER, "2026-11-13", vat="0.00", rate="0.000000", **resico_))  # sin leyenda
        self.write(U[10], invoice(U[10], PERSON, "2026-09-05", method="PPD", **resico_), "2026-09")  # pagada en noviembre
        self.write(U[11], complement(U[11], PERSON, "2026-11-20", U[10], "1160.00", "1000.00", "160.00"))
        self.write(U[12], invoice(U[12], PERSON, "2026-08-05", **resico_), "2026-08")  # otro mes

    def write(self, uuid, content, month="2026-11"):
        path = self.base / "Recibidos" / RFC / month / f"{uuid}.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def cfdis(self):
        return diot.collect(self.base / "Recibidos" / RFC, RFC, workers=2)[0]

    def test_states(self):
        rows = {row.cfdi.uuid: row for row in resico.review(self.cfdis())}
        self.assertEqual({uuid: row.state for uuid, row in rows.items()}, {
            U[1]: resico.RIGHT, U[2]: resico.MISSING, U[3]: resico.OTHER_RATE, U[4]: resico.RIGHT, U[5]: resico.OTHER_REGIME,
            U[8]: resico.EXEMPT, U[9]: resico.MISSING, U[10]: resico.MISSING, U[12]: resico.MISSING})
        self.assertEqual((rows[U[2]].base, rows[U[2]].expected, rows[U[2]].missing), (1000, D("12.50"), D("12.50")))
        self.assertEqual((rows[U[3]].base, rows[U[3]].missing), (1000, D("-87.50")))  # las retenciones no cambian la base
        self.assertEqual((rows[U[8]].expected, rows[U[8]].missing), (0, 0))
        self.assertNotIn(U[2], {row.cfdi.uuid for row in resico.review(self.cfdis(), {U[2]: "0"})})  # cancelada

    def test_period_and_excel(self):
        start, end = date(2026, 11, 1), date(2026, 11, 30)
        result = resico.check(self.base, RFC, start, end)
        found = {row.cfdi.uuid for row in result.rows}
        self.assertIn(U[10], found)  # de septiembre, pagada en noviembre
        self.assertNotIn(U[12], found)
        self.assertIn("3 factura(s) de personas físicas RESICO sin la retención de ISR del 1.25%: faltó retener 37.50.", resico.summary(result.rows))
        book = load_workbook(resico.write_excel(result, start, end, self.base / "salida" / "r.xlsx"))
        self.assertEqual(book.sheetnames, ["Resumen", "Por revisar", "Todas"])
        self.assertEqual((book["Por revisar"].max_row, book["Todas"].max_row), (6, 9))
        self.assertEqual(book["Resumen"]["B2"].value, PERSON)  # primero quien tiene más por revisar

    def test_month_uses_the_diot(self):
        cfdis = self.cfdis()
        sheet = diot.build(cfdis, RFC, "2026-11")
        sheet.received = cfdis
        rows = {row.cfdi.uuid: row for row in resico.of_month(sheet)}
        self.assertEqual(rows[U[10]].paid, [date(2026, 11, 20)])
        self.assertNotIn(U[12], rows)
        next(entry for entry in sheet.entries if entry.invoice == U[2]).enters = False
        self.assertNotIn(U[2], {row.cfdi.uuid for row in resico.of_month(sheet)})


if __name__ == "__main__":
    unittest.main()

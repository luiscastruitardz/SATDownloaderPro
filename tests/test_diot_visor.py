"""Comparativa de la DIOT contra el visor del SAT."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

from reports import diot, diot_visor
from tests.test_diot import RFC, U, complement, invoice

HEADER_PUE = ["Periodo", "Canceladas", "Vigentes", "Subtotal", "Descuento", "Subtotal", "ISR", "IVA", "IEPS", "PODEBI",
              "POINBI", "No objeto", "Exento", 0, 0.08, 0.16, 0.08, 0.16, "Base", "Impuesto"]
HEADER_CP = ["Periodo", "Canceladas", "Vigentes", "pagado s/impto", "ISR", "IVA", "IEPS", "PODEBI", "POINBI", "No objeto",
             "Exento", 0, 0.08, 0.16, 0.08, 0.16, "Base", "Impuesto", "pagado"]


def visor_sheet(book, pue_base, pue_vat, pay_base, pay_vat):
    sheet = book.create_sheet("Visor I")
    issued = [None] * 20
    issued[0], issued[2], issued[15] = "Noviembre", 99, 999999
    pue = [None] * 20
    pue[0], pue[2], pue[15], pue[17] = "Noviembre", 2, pue_base, pue_vat
    pay = [None] * 19
    pay[0], pay[2], pay[13], pay[15], pay[18] = "Noviembre", 1, pay_base, pay_vat, pay_base + pay_vat
    for row in (["Suma de facturas vigentes emitidas tipo ingreso pue"], HEADER_PUE, issued, [],
                ["Suma de facturas vigentes recibidas tipo ingreso pue"], [None, "Número de facturas"], HEADER_PUE, pue, [],
                ["Suma de facturas vigentes recibidas tipo ingreso comp pago"], [None, "Número de facturas"], HEADER_CP, pay):
        sheet.append(row)


def new_visor_sheet(book, received=("PUE", "PPD", "PAGO")):
    """Acomodo «Naturaleza / Tipo» del visor, con la falta de ortografía del Excel real."""

    sheet = book.create_sheet("Visor I")

    def table(side, kind, count, base, vat):
        paid = kind == "PAGO"
        line = [None] * (19 if paid else 20)
        line[0], line[2] = "Noviembre", count
        line[13 if paid else 15], line[15 if paid else 17] = base, vat
        for row in (["Naturalesa:", side], ["Tipo:", kind], [None, "Número de facturas"],
                    HEADER_CP if paid else HEADER_PUE, line, []):
            sheet.append(row)

    for kind in ("Todos", "PUE", "PPD", "PAGO"):
        table("Emitidos", kind, 99, 999999, 159999)
    amounts = {"PUE": (2, 2000, 320), "PPD": (77, 888888, 142222), "PAGO": (1, 1000, 160)}
    for kind in received:
        table("Recibidos", kind, *amounts[kind])


class VisorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        folder = self.base / "Recibidos" / RFC / "2026-11"
        folder.mkdir(parents=True)
        files = {
            U[1]: invoice(U[1], "PUE010101AAA", "2026-11-05"),  # pagada en el mes
            U[2]: invoice(U[2], "PUE010101AAA", "2026-11-20"),  # pagada en diciembre
            U[3]: invoice(U[3], "PUE010101AAA", "2026-10-20", subtotal="500.00", vat="80.00"),  # de octubre, pagada en noviembre
            U[4]: invoice(U[4], "PPD010101AAA", "2026-10-01", method="PPD"),
            U[5]: complement(U[5], "PPD010101AAA", "2026-11-10", U[4], "1160.00", "1000.00", "160.00"),
            U[6]: invoice(U[6], "PUE010101AAA", "2026-11-25", kind="E", subtotal="100.00", vat="16.00"),
            U[7]: invoice(U[7], "SINPAGO01AAA", "2026-11-28", subtotal="200.00", vat="32.00"),  # sin pago
        }
        for uuid, xml in files.items():
            (folder / f"{uuid}.xml").write_text(xml, encoding="utf-8")
        self.book = self.base / "BANCOS 2026.xlsx"
        book = Workbook()
        control = book.active
        control.title = "CFDI Microsip"
        for row in (
            ["UUID", "Fecha", "Metodo de Pago", "Total MXN", "Estatus SAT", "Fecha Pago", "Pagado", "Fecha CP", "Importe CP"],
            [U[1], datetime(2026, 11, 5), "PUE", 1160, "VIGENTE", datetime(2026, 11, 6), 1160],
            [U[2], datetime(2026, 11, 20), "PUE", 1160, "VIGENTE", datetime(2026, 12, 3), 1160],
            [U[3], datetime(2026, 10, 20), "PUE", 580, "VIGENTE", datetime(2026, 11, 3), 580],
            [U[4], datetime(2026, 10, 1), "PPD", 1160, "VIGENTE", datetime(2026, 11, 10), 1160, datetime(2026, 11, 10), 1160],
        ):
            control.append(row)
        visor_sheet(book, 2000, 320, 1000, 160)  # el visor no trae la U[7]
        book.save(self.book)
        self.sheet = diot.prepare(self.base, RFC, "2026-11", self.book)

    def _compare(self):
        return diot_visor.compare(self.sheet, diot_visor.read_visor(self.book, "2026-11"), self.book)

    def test_reads_only_the_received_tables(self):
        visor = diot_visor.read_visor(self.book, "2026-11")
        self.assertEqual(visor.sheet, "Visor I")
        self.assertEqual((visor.pue["count"], visor.pue["b16"], visor.pue["i16"]), (2, 2000, 320))
        self.assertEqual((visor.payments["b16"], visor.payments["i16"], visor.payments["ret_iva"]), (1000, 160, 0))

    def test_reads_the_new_layout(self):
        old = diot_visor.read_visor(self.book, "2026-11")
        book = Workbook()
        new_visor_sheet(book)
        path = self.base / "BANCOS nuevo 2026.xlsx"
        book.save(path)
        self.assertEqual(diot_visor.read_visor(path, "2026-11"), old)

    def test_new_layout_without_payments(self):
        book = Workbook()
        new_visor_sheet(book, received=("PUE", "PPD"))
        path = self.base / "incompleto.xlsx"
        book.save(path)
        with self.assertRaisesRegex(ValueError, "falta la tabla"):
            diot_visor.read_visor(path, "2026-11")

    def test_other_year_and_missing_tables(self):
        with self.assertRaises(ValueError):
            diot_visor.read_visor(self.book, "2025-11")
        other = self.base / "otro.xlsx"
        Workbook().save(other)
        self.assertIsNone(diot_visor.read_visor(other, "2026-11"))

    def test_bridge_explains_every_peso(self):
        bridge = {concept: (count, value, vat) for concept, count, value, vat in self._compare().bridge}
        self.assertEqual(bridge["CFDI distintos entre el visor y los XML descargados"][1:], (200, 32))
        self.assertEqual(bridge[diot_visor.OTHER_MONTH], (1, -1000, -160))
        self.assertEqual(bridge[diot_visor.PUE_PENDING], (1, -200, -32))
        self.assertEqual(bridge[diot_visor.PUE_EARLIER], (1, 500, 80))
        self.assertEqual(bridge[diot_visor.CREDITS], (1, -100, -16))
        start = bridge["XML descargados, con el criterio del visor"]
        moved = [bridge[cause] for cause in diot_visor.CAUSES if cause in bridge]
        final = bridge["DIOT del mes"]
        self.assertEqual(start[1] + sum(item[1] for item in moved), final[1])
        self.assertEqual(start[2] + sum(item[2] for item in moved), final[2])
        self.assertEqual(final[2], Decimal("384"))  # 160 + 80 + 160 - 16

    def test_marked_no(self):
        for entry in self.sheet.entries:
            if entry.invoice == U[7]:
                entry.enters = False
        causes = {item.invoice: item.cause for item in self._compare().differences}
        self.assertEqual(causes[U[7]], diot_visor.MARKED_NO)
        self.assertNotIn(U[1], causes)
        self.assertNotIn(U[4], causes)

    def test_excel(self):
        comparison = self._compare()
        book = load_workbook(diot_visor.write_excel(comparison, self.base / "salida.xlsx"))
        self.assertEqual(book.sheetnames, ["Comparativa", "Del visor a la DIOT", "Facturas que difieren", "XML del mes"])
        for page in book:
            self.assertIsNotNone(page["A2"].value, page.title)
        self.assertEqual(book["Facturas que difieren"].max_row - 1, len(comparison.differences))


if __name__ == "__main__":
    unittest.main()

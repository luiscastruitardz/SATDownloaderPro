"""Posibles facturas duplicadas entre proveedores (datos inventados)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

from reports import diot, duplicates
from tests.test_diot import RFC, complement, invoice

A, B, C = "AAB010101AB1", "BBC010101BC2", "CCD010101CD3"
NAMES = {A: "COCINAS DEL NORTE", B: "BANQUETES LUNA", C: "FLETES RAPIDOS"}


def uid(number):
    return f"00000000-0000-0000-0000-{number:012d}"


class DuplicatesTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        self.folder = self.base / "Recibidos" / RFC / "2026-08"
        self.folder.mkdir(parents=True)

    def put(self, number, issuer, content):
        content = content.replace(f"PROVEEDOR {issuer}", NAMES[issuer])
        (self.folder / f"{uid(number)}.xml").write_text(content, encoding="utf-8")

    def bill(self, number, issuer, day, subtotal, method="PUE", kind="I"):
        vat = (Decimal(subtotal) * Decimal("0.16")).quantize(Decimal("0.01"))
        self.put(number, issuer, invoice(uid(number), issuer, day, method=method, kind=kind, subtotal=subtotal, vat=str(vat)))

    def find(self, statuses=None, control=None, bank=None):
        cfdis, _ = diot.collect(self.base / "Recibidos" / RFC, RFC)
        return duplicates.find(cfdis, statuses, control, bank)

    def paid(self, number, day):
        return diot.PaidRow(uid(number), "PUE", None, Decimal(0), day, None, Decimal(0), "")

    def bank(self, *rows):
        return [duplicates.Transfer(day, duplicates.name_words(name), Decimal(value)) for day, name, value in rows]

    # -- mismo importe -------------------------------------------------

    def test_large_invoice_repeated_by_another_supplier(self):
        self.bill(1, A, "2026-08-01", "20000.10")
        self.bill(2, B, "2026-08-20", "20000.10")
        found = self.find()
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0].kind, found[0].invoice.issuer, found[0].other_rfc), (duplicates.SAME, B, A))
        self.assertEqual((found[0].total, found[0].vat), (Decimal("23200.12"), Decimal("3200.02")))

    def test_cancelled_same_supplier_and_credit_notes_do_not_count(self):
        self.bill(1, A, "2026-08-01", "20000.10")
        self.bill(2, A, "2026-08-02", "20000.10")
        self.bill(3, B, "2026-08-20", "20000.10")
        self.bill(4, C, "2026-08-20", "20000.10", kind="E")
        self.assertEqual(self.find({uid(3): "0"}), [])

    def test_small_single_coincidences_are_ignored_but_a_series_is_not(self):
        for number, value in enumerate(("500.00", "700.00"), start=1):
            self.bill(number, A, "2026-08-01", value)
            self.bill(number + 10, B, "2026-08-09", value)
        self.assertEqual(self.find(), [])
        for number, value in enumerate(("4000.10", "4100.20", "4200.30"), start=3):
            self.bill(number, A, "2026-08-01", value)
            self.bill(number + 10, B, "2026-08-09", value)
        self.assertEqual(len(self.find()), 5)

    def test_far_apart_invoices_are_not_related(self):
        self.bill(1, A, "2026-01-01", "20000.10")
        self.bill(2, B, "2026-08-20", "20000.10")
        self.assertEqual(self.find(), [])

    def test_each_invoice_is_used_once(self):
        self.bill(1, A, "2026-08-01", "20000.10")
        self.bill(2, A, "2026-08-15", "20000.10")
        self.bill(3, B, "2026-08-16", "20000.10")
        found = self.find()
        self.assertEqual([item.others[0].uuid for item in found], [uid(2)])

    def test_says_if_each_one_has_its_own_payment(self):
        self.bill(1, A, "2026-08-01", "20000.10")
        self.bill(2, B, "2026-08-20", "20000.10")
        only = self.find(control={uid(1): self.paid(1, date(2026, 8, 2))})
        self.assertIn("Solo hay pago de COCINAS DEL NORTE", only[0].detail)
        both = self.find(control={uid(1): self.paid(1, date(2026, 8, 2)), uid(2): self.paid(2, date(2026, 8, 21))})
        self.assertIn("Cada una tiene su pago", both[0].detail)
        self.assertEqual(both[0].kind, duplicates.SEPARATE)
        self.assertEqual(duplicates.Result(RFC, both).alerts, [])

    def test_round_prices_of_a_usual_supplier_are_ignored(self):
        for number, value in enumerate(("4000.00", "5000.00", "6000.00"), start=1):  # totales en pesos cerrados
            self.bill(number, A, "2026-08-01", value)
            self.bill(number + 10, B, "2026-08-09", value)
        self.assertEqual(len(self.find()), 3)  # todo lo que facturan coincide
        for number in range(20, 30):
            self.bill(number, A, "2026-08-05", f"{number}.33")
            self.bill(number + 10, B, "2026-08-05", f"{number + 50}.33")
        self.assertEqual(self.find(), [])

    # -- suma ----------------------------------------------------------

    def test_invoice_equal_to_the_sum_of_another_suppliers_day(self):
        self.bill(1, A, "2026-08-01", "30000.00")
        self.bill(2, A, "2026-08-01", "25000.00")
        self.bill(3, B, "2026-08-20", "55000.00", method="PPD")
        found = self.find()
        self.assertEqual([item.kind for item in found], [duplicates.SUM])
        self.assertEqual({item.uuid for item in found[0].others}, {uid(1), uid(2)})
        self.assertIn("emitidas el 01/08/2026", found[0].detail)

    def test_sum_by_payment_day(self):
        self.bill(1, A, "2026-08-01", "30000.00")
        self.bill(2, A, "2026-08-03", "25000.00")
        self.bill(3, B, "2026-08-20", "55000.00", method="PPD")
        self.assertEqual(self.find(), [])
        day = date(2026, 8, 5)
        found = self.find(control={uid(1): self.paid(1, day), uid(2): self.paid(2, day)})
        self.assertEqual(len(found), 1)
        self.assertIn("pagadas el 05/08/2026", found[0].detail)

    def test_sum_takes_the_group_closest_to_its_payment(self):
        for number, day in ((1, "2026-07-01"), (3, "2026-08-01"), (5, "2026-09-01")):
            self.bill(number, A, day, "30000.00")
            self.bill(number + 1, A, day, "25000.00")
        self.bill(7, B, "2026-09-02", "55000.00", method="PPD")
        self.put(8, B, complement(uid(8), B, "2026-07-30", uid(7), "63800.00", "55000.00", "8800.00"))
        found = self.find()
        self.assertEqual(len(found), 1)
        self.assertIn("01/08/2026", found[0].detail)

    # -- banco ---------------------------------------------------------

    def _complement(self):
        self.bill(1, A, "2026-08-01", "100.00")
        self.bill(2, B, "2026-08-20", "20000.10", method="PPD")
        self.put(3, B, complement(uid(3), B, "2026-08-05", uid(2), "23200.00", "20000.10", "3200.00"))

    def test_complement_paid_in_the_bank_to_another_supplier(self):
        self._complement()
        day = date(2026, 8, 5)
        found = self.find(bank=self.bank((day, "COCINAS", "13200"), (day, "COCINAS DEL NORTE SA DE CV", "10000")))
        self.assertEqual([item.kind for item in found], [duplicates.BANK])
        self.assertEqual((found[0].other_rfc, found[0].vat, found[0].paid), (A, Decimal("3200.00"), day))

    def test_no_warning_when_the_bank_shows_the_right_supplier(self):
        self._complement()
        self.assertEqual(self.find(bank=self.bank(
            (date(2026, 8, 5), "COCINAS", "23200"), (date(2026, 8, 7), "BANQUETES LUNA", "23200"))), [])

    def test_one_bank_payment_in_two_complements(self):
        self._complement()
        self.put(4, B, complement(uid(4), B, "2026-08-05", uid(2), "11600.00", "10000.00", "1600.00"))
        found = self.find(bank=self.bank((date(2026, 8, 5), "COCINAS", "34800")))
        self.assertEqual([(item.kind, item.difference) for item in found], [(duplicates.BANK, Decimal(0))] * 2)

    def test_unknown_beneficiary_is_not_accused(self):
        self._complement()
        self.assertEqual(self.find(bank=self.bank((date(2026, 8, 5), "JUAN PEREZ", "23200"))), [])

    def test_beneficiary_names(self):
        self.assertEqual(duplicates.beneficiary(
            "AB12 SPEI. BANCO. 012345678901234567. COCINAS. 058-05/08/2026. 1. PAGO FACTURA"), "COCINAS")
        self.assertEqual(duplicates.beneficiary("BANQUETES LUNA SA DE CV (BE) Traspaso a cuenta: 1"), "BANQUETES LUNA SA DE CV")
        self.assertEqual(duplicates.beneficiary("(BE) Traspaso a cuenta: 081"), "")
        self.assertEqual(duplicates.name_words("Banquetes Lúna, S.A. de C.V."), {"banquetes", "luna"})

    # -- completo ------------------------------------------------------

    def _book(self):
        path = self.base / "bancos.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.append(["", "EMPRESA"])
        sheet.append(["Fecha", "Descripción", "Referencia", "Cargo", "Abonos"])
        sheet.append([date(2026, 8, 5), "X SPEI. BANCO. 012345678901234567. COCINAS. 058. 1. PAGO", "", 23200, None])
        sheet.append([date(2026, 8, 6), "X SPEI. BANCO. 012345678901234567. COCINAS. 058. 1. DEVUELTO", "", None, 500])
        control = book.create_sheet("CFDI Microsip")
        control.append(["UUID", "Fecha Pago", "Fecha CP"])
        control.append([uid(1), date(2026, 8, 5), None])
        book.save(path)
        return path

    def test_check_filters_by_period_and_writes_excel(self):
        self._complement()
        book = self._book()
        self.assertEqual(duplicates.check(self.base, RFC, date(2026, 1, 1), date(2026, 1, 31), book).findings, [])
        result = duplicates.check(self.base, RFC, date(2026, 8, 1), date(2026, 8, 31), book)
        self.assertEqual((len(result.findings), result.bank_rows), (1, 1))
        self.assertEqual(result.without_metadata, 1)
        path = duplicates.write_excel(result, date(2026, 8, 1), date(2026, 8, 31), self.base / "salida" / "dup.xlsx")
        out = load_workbook(path)
        self.assertEqual(out.sheetnames, ["Resumen", "Detalle"])
        self.assertEqual([cell.value for cell in out["Resumen"][2]][:5],
                         [duplicates.BANK, NAMES[B], B, NAMES[A], A])
        self.assertEqual(out["Detalle"].max_row, 2)

    def test_diot_warns_before_crediting(self):
        self.bill(1, A, "2026-08-01", "20000.10")
        self.bill(2, B, "2026-08-20", "20000.10")
        sheet = diot.prepare(self.base, RFC, "2026-08")
        self.assertEqual(len(sheet.duplicates), 1)
        self.assertIn("BANQUETES LUNA", sheet.duplicates[0])
        self.assertEqual(len(sheet.entries), 2)  # avisa, no decide
        self.assertEqual(diot.prepare(self.base, RFC, "2026-07").duplicates, [])

    def test_diot_warns_of_a_payment_to_another_supplier(self):
        self._complement()
        book = self._book()
        control = load_workbook(book)
        control["CFDI Microsip"].append([uid(2), None, date(2026, 8, 5)])
        control.save(book)
        sheet = diot.prepare(self.base, RFC, "2026-08", book)
        self.assertEqual(len(sheet.duplicates), 1)
        self.assertIn("salieron del banco a COCINAS DEL NORTE", sheet.duplicates[0])


if __name__ == "__main__":
    unittest.main()

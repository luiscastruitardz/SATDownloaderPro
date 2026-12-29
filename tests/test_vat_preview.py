"""«Previo de IVA»: cruce del banco con las facturas, corte por fecha, visor y la ventana."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import types
import unittest
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

from openpyxl import Workbook, load_workbook

from reports import vat_preview, xml_review
from reports.vat_preview import CONFIRM, INVOICED, NO_INVOICE, NO_VAT, Invoice, Move
from tests.test_diot import RFC, U, complement, invoice
from tests.test_taxes import CLIENT, issued
from tests.test_vat_check import CHARGED, COMPANY, CREDIT, HEADER, folio, move

UNTIL = date(2026, 11, 24)
CONTROL = ["Fecha", "Folio", "UUID", "RFC {}", "Nombre {}", "Metodo de Pago", "Total MXN", "Retenido IVA", "IVA 16%", "IVA 8%",
           "Estatus SAT", "Fecha Pago", "Poliza Pago", "Pagado"]
VISOR = ["Periodo", "Canceladas", "Vigentes", "Subtotal", 0.08, 0.16, 0.08, 0.16]


def bill(number, name, total, day=date(2026, 11, 10), rfc="", vat=None, folio="", method="PUE"):
    total = D(total)
    vat = (total / D("1.16") * D("0.16")).quantize(D("0.01")) if vat is None else D(vat)
    return Invoice(f"U{number}", folio or f"F{number}", day, rfc or f"RFC{name[:6]}", name, method, total, vat, total)


def pay(row, text, amount, day=date(2026, 11, 12)):
    return Move(row, day, text, D(amount))


def control(number, day, who, total, vat, policy="SIN P", paid=None, method="PUE", status="VIGENTE", rfc="AAA010101AAA", kept=0):
    settled = total if policy != "SIN P" else 0
    return [day, f"F{number}", f"{number:036d}", rfc, who, method, total, kept, vat, 0, status, paid, policy, settled]


class MatchTests(unittest.TestCase):
    def check(self, moves, bills, **options):
        vat_preview.match(moves, bills, **options)
        return [(one.kind, one.folios, one.vat) for one in moves]

    def test_same_supplier_and_amount(self):
        bills = [bill(1, "ACEROS NORTEÑOS", 1160), bill(2, "PAPELERA CENTRAL", 1160, vat=0)]
        self.assertEqual(self.check([pay(1, "SPEI. BBVA MEXICO. PAPELERA CENTRAL SA DE CV", "1160.00")], bills), [(INVOICED, "F2", 0)])
        # Solo coincide el importe: no se suma.
        self.assertEqual(self.check([pay(1, "SPEI. BBVA MEXICO. FULANO", "580.55")], [bill(3, "ACEROS", "580.55")]), [(CONFIRM, "F3", 0)])
        self.assertEqual(self.check([pay(1, "SPEI. FULANO", "77")], bills), [(NO_INVOICE, "", 0)])

    def test_two_invoices_of_the_same_amount(self):
        same = [bill(1, "ACEROS", 1160), bill(2, "ACEROS", 1160)]
        self.assertEqual(self.check([pay(1, "ACEROS", 1160)], same), [(INVOICED, "F1", 160)])
        other = [bill(101, "ACEROS", 1160), bill(202, "ACEROS", 1160, vat=0)]
        self.assertEqual(self.check([pay(1, "ACEROS", 1160)], other), [(CONFIRM, "F101", 0)])
        self.assertEqual(self.check([pay(1, "ACEROS. 058-12/11/2026. PAGO DE FACT 202 PLANTA", 1160)], other), [(INVOICED, "F202", 0)])

    def test_payment_that_names_its_invoice_goes_first(self):
        bills = [bill(101, "ACEROS", 1160), bill(202, "ACEROS", 1160)]
        found = self.check([pay(1, "ACEROS. PAGO MATERIAL", 1160), pay(2, "ACEROS. PAGO FACT 101", 1160)], bills)
        self.assertEqual([one[1] for one in found], ["F202", "F101"])

    def test_several_invoices_in_one_payment(self):
        bills = [bill(number, "ACEROS", 1000 + number, day=date(2026, 11, number)) for number in range(1, 10)]
        self.assertEqual(self.check([pay(1, "ACEROS", sum(1000 + number for number in range(2, 9)))], bills)[0][1],
                         "F2, F3, F4, F5, F6, F7, F8")
        self.assertEqual(self.check([pay(1, "ACEROS", 1001 + 1009)], [bills[0], bills[4], bills[8]])[0][1], "F1, F9")

    def test_several_payments_for_one_invoice(self):
        moves = [pay(1, "ACEROS", 700), pay(2, "ACEROS", 400), pay(3, "ACEROS", 60), pay(4, "ACEROS", 700)]
        self.check(moves, [bill(1, "ACEROS", 1160)])
        self.assertEqual([one.kind for one in moves], [INVOICED, INVOICED, INVOICED, NO_INVOICE])
        self.assertEqual(sum(one.vat for one in moves), 160)
        # Muy lejos de la factura no se juntan.
        far = [pay(1, "ACEROS", 700), pay(2, "ACEROS", 460)]
        self.check(far, [bill(1, "ACEROS", 1160, day=date(2026, 10, 1))])
        self.assertEqual({one.kind for one in far}, {NO_INVOICE})

    def test_partial_payment_needs_confirmation(self):
        one = pay(1, "ACEROS. PAGO FACT 101", 580)
        self.check([one], [bill(101, "ACEROS", 1160)])
        self.assertEqual((one.kind, one.vat, one.possible), (CONFIRM, 0, 80))

    def test_supplier_by_account(self):
        text = "(BE) Traspaso a cuenta: 012345678901. pago"
        bills = [bill(1, "ACEROS", 1160, rfc="ACE")]
        self.assertEqual(self.check([pay(1, text, 1160)], bills, accounts={"012345678901": {"ACE"}}), [(INVOICED, "F1", 160)])


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        self.credit = [move(CREDIT, "E 1", "F1", "PROVEEDOR UNO", 160), move(CREDIT, "E 2", "F9", "DESPUES", 99, day=datetime(2026, 11, 28)),
                       move(CREDIT, "D 1", "", "Cancelacion de Iva", 0, 259, day=datetime(2026, 11, 30))]
        self.charged = [move(CHARGED, "I 1", "F21", "CLIENTE UNO", 0, 320), move(CHARGED, "I 9", "F29", "PUBLICO", 0, 32, day=datetime(2026, 11, 30))]
        day = datetime(2026, 11, 5)
        self.received = [
            control(1, day, "PROVEEDOR UNO", 1160, 160, "E 1", datetime(2026, 11, 9)),
            control(2, day, "ACEROS NORTE", 2320, 320), control(3, day, "PAPELERA", 580, 80, status="CANCELADO"),
            control(4, day, "FERRETERA", 1740, 240), control(5, datetime(2026, 11, 26), "ACEROS NORTE", 348, 48),
        ]
        self.issued = [
            control(21, day, "CLIENTE UNO", 2320, 320, "I 1", datetime(2026, 11, 9), method="PPD", kept=20),
            control(22, day, "CLIENTE DOS", 11600, 1600, method="PPD"), control(23, day, "CLIENTE DOS", 23200, 3200, method="PPD"),
            control(29, datetime(2026, 11, 30), "PUBLICO EN GENERAL", 232, 32, "I 9", datetime(2026, 11, 30), rfc="XAXX010101000"),
        ]
        self.bank = [
            [datetime(2026, 11, 9), "PROVEEDOR UNO", 1160, None, "E 1"], [datetime(2026, 11, 10), "SPEI. ACEROS NORTE. pago", 2320, None, "BUSCAR"],
            [datetime(2026, 11, 10), "Comisión Transferencia - envío", 6, None, "BUSCAR"],
            [datetime(2026, 11, 10), "IVA de Comisión Transferencia - envío", 0.96, None, "BUSCAR"],
            [datetime(2026, 11, 11), "NÓMINA QUINCENA", 5000, None, "BUSCAR"], [datetime(2026, 11, 25), "ACEROS NORTE", 348, None, "BUSCAR"],
            [datetime(2026, 11, 12), "FERRETERA. PAGO", 1740, None, "E 7"],
            # Depósitos: cafetería (uno con la póliza del 30), un cobro, un préstamo y uno sin explicación.
            [datetime(2026, 11, 10), "SPEI. TERMINAL", None, 116, "I 9"], [datetime(2026, 11, 11), "SPEI. JUAN. prestamo", None, 58, "BUSCAR"],
            [datetime(2026, 11, 12), "SPEI 1A2B-3C4D", None, 11600, "BUSCAR"], [datetime(2026, 11, 13), "PRESTAMO CASA MATRIZ", None, 500000, "BUSCAR"],
            [datetime(2026, 11, 14), "SPEI. TERCERO", None, 45000, "BUSCAR"], [datetime(2026, 11, 14), "SPEI 9F9F-0000", None, 777, "BUSCAR"],
        ]

    def book(self, name="BANCOS 2026 PRUEBA.xlsx", without=()):
        book = Workbook()
        book.remove(book.active)
        sheets = {
            "Bancos": [["PRUEBA GOURMET"], [None], ["Fecha", "Descripción", "Cargo", "Abonos", "Póliza"], *self.bank],
            "CFDI Recibidos": [["PRUEBA GOURMET"], [title.format("Emisor") for title in CONTROL], *self.received],
            "CFDI Emitidos": [["PRUEBA GOURMET"], [title.format("Receptor") for title in CONTROL], *self.issued],
            "IVA Acre": [["PRUEBA GOURMET"], HEADER, *self.credit], "IVA Tras": [["PRUEBA GOURMET"], HEADER, *self.charged],
            "Visor I": [row for side in ("Emitidos", "Recibidos") for kind, vat in (("Todos", 9999), ("PUE", 0 if side == "Emitidos" else 720), ("PAGO", 320 if side == "Emitidos" else 0))
                        for row in (["Naturalesa:", side], ["Tipo:", kind], VISOR, ["Octubre", 0, 0, 0, 0, 0, 0, 1], ["Noviembre", 0, 1, 0, 0, 0, 0, vat])],
        }
        for title, rows in sheets.items():
            if title not in without:
                sheet = book.create_sheet(title)
                for row in rows:
                    sheet.append(row)
        path = self.base / name
        book.save(path)
        return path

    def write(self, side, uuid, content):
        path = self.base / side / RFC / "2026-11" / f"{uuid}.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def prepare(self, until=UNTIL, **options):
        return vat_preview.prepare(self.base, RFC, until, self.book(**options), COMPANY, xml_review.Cache(self.base / "v.db"))

    def test_adds_what_the_books_do_not_have_yet(self):
        result = self.prepare()
        self.assertEqual([one.vat for one in result.charged], [320])
        self.assertEqual([(one.reference, one.vat) for one in result.collected], [("F22", 1600)])
        # El depósito con póliza del 30 todavía no estaba registrado al 24; el «prestamo» chico lo escribió un cliente.
        self.assertEqual((sum(one.amount for one in result.public), result.public_vat), (174, 24))
        self.assertEqual([one.vat for one in result.credited], [160])
        self.assertEqual([(one.folios, one.vat) for one in result.paid], [("F2", 320)])
        self.assertEqual((sum(one.vat for one in result.fees), result.withheld), (D("0.96"), 20))
        self.assertEqual(result.net, 320 + 1600 + 24 - 160 - 320 - D("0.96") - 20)
        self.assertEqual(result.booked, 320 - 160 - 20)
        self.assertEqual(result.days()[-1][3], result.net + 20)
        self.assertEqual([(one.kind, one.amount) for one in result.deposits], 
                         [(CONFIRM, 45000), (CONFIRM, 777), (NO_VAT, 500000)])
        self.assertEqual(result.warnings, [])

    def test_payment_booked_without_vat(self):
        result = self.prepare()
        first = result.unsettled[0]
        self.assertEqual((first.kind, first.folios, first.possible, first.vat), (CONFIRM, "F4", 240, 0))
        self.assertIn("Ya tiene póliza E 7", first.detail)
        self.assertEqual([one.folio for one in result.payable], ["F4"])

    def test_cut_off_date(self):
        result = self.prepare(date(2026, 11, 30))
        self.assertEqual(([one.vat for one in result.charged], [one.vat for one in result.credited]), ([320, 32], [160, 99]))
        self.assertEqual([one.amount for one in result.public], [58])
        self.assertEqual([one.folios for one in result.paid], ["F2", "F5"])
        self.assertIn("banco al 25/11", result.warnings[0])
        with self.assertRaisesRegex(ValueError, "no hay Excel de Bancos de 2027"):
            self.prepare(date(2027, 1, 5))

    def test_projection_and_marks(self):
        result = self.prepare()
        self.assertEqual([one.folio for one in result.receivable], ["F23"])
        marked = {result.receivable[0].uuid, result.payable[0].uuid, "otra"}
        self.assertEqual(result.projected(marked), result.net + 3200 - 240)
        vat_preview.save_marks(self.base, "2026-11", marked)
        self.assertEqual(vat_preview.load_marks(self.base, "2026-11"), marked)
        self.assertEqual(vat_preview.load_marks(self.base, "2026-12"), set())

    def test_uses_xml_that_are_not_in_the_book(self):
        self.write("Recibidos", U[8], folio(invoice(U[8], "CAHC721020H90", "2026-11-05", subtotal="3000.00", vat="480.00"), "B8"))
        self.write("Emitidos", U[1], issued(folio(invoice(U[1], CLIENT, "2026-11-06", method="PPD"), "CL1")))
        self.write("Emitidos", U[2], issued(complement(U[2], CLIENT, "2026-11-07", U[1], "580.00", "500.00", "80.00")))
        self.bank.append([datetime(2026, 11, 13), "RFC:CAHC721020H90. PAGO", 3480, None, "BUSCAR"])
        self.bank.append([datetime(2026, 11, 7), "SPEI. CLIENTE", None, 580, "BUSCAR"])
        result = self.prepare()
        self.assertIn(("B8", 480), [(one.folios, one.vat) for one in result.paid])
        self.assertIn(("CL1", 80), [(one.reference, one.vat) for one in result.collected])
        self.assertEqual(result.public_vat, 24)  # el depósito del complemento no se suma otra vez

    def test_ignores_xml_saved_in_the_wrong_folder(self):
        before = self.prepare()
        self.write("Recibidos", U[1], issued(folio(invoice(U[1], CLIENT, "2026-11-06"), "CL1")))
        self.write("Emitidos", U[8], folio(invoice(U[8], "CAHC721020H90", "2026-11-05"), "B8"))
        after = self.prepare()
        self.assertEqual([one.folio for one in after.payable], [one.folio for one in before.payable])
        self.assertEqual([one.folio for one in after.receivable], [one.folio for one in before.receivable])
        self.assertEqual(after.net, before.net)

    def test_global_invoice_replaces_the_estimate(self):
        self.issued[-1] = control(29, datetime(2026, 11, 20), "PUBLICO EN GENERAL", 174, 24, rfc="XAXX010101000")
        result = self.prepare()
        self.assertEqual((result.public, [one.reference for one in result.collected]), ([], ["F22", "F29"]))

    def test_against_the_sat_view(self):
        self.write("Recibidos", U[8], folio(invoice(U[8], "CAHC721020H90", "2026-11-05", subtotal="500.00", vat="80.00"), "B8"))
        charged, credited = self.prepare().visor
        self.assertEqual((charged.visor, charged.preview), (320, 1944))
        self.assertEqual((credited.visor, credited.xml, credited.preview), (720, 80, D("480.96")))
        for one in (charged, credited):
            self.assertEqual(sum(item.vat for item in one.differences), one.preview - one.visor)
        self.assertIn((vat_preview.ONLY_VISOR, "B8", -80), [(item.side, item.reference, item.vat) for item in credited.differences])
        self.assertIn((vat_preview.ONLY_PREVIEW, "F2", 320), [(item.side, item.reference, item.vat) for item in credited.differences])
        # El visor no suma las PUE recibidas en efectivo.
        self.write("Recibidos", U[9], folio(invoice(U[9], "CAHC721020H90", "2026-11-06"), "B9").replace("MetodoPago=", 'FormaPago="01" MetodoPago=', 1))
        self.assertEqual(self.prepare().visor[1].xml, 80)
        self.assertEqual(self.prepare(without=("Visor I",)).visor, [])

    def test_missing_sheet_and_other_company(self):
        with self.assertRaisesRegex(ValueError, "«Bancos»"):
            self.prepare(without=("Bancos",))
        with self.assertRaisesRegex(ValueError, "es de PRUEBA GOURMET"):
            vat_preview.read_books(self.book(), "OTRA EMPRESA")

    def test_excel(self):
        result = self.prepare()
        book = load_workbook(vat_preview.write_excel(result, {result.receivable[0].uuid}, self.base / "previo.xlsx"))
        rows = {row[0]: row[1] for row in book["Resumen"].iter_rows(min_row=2, values_only=True)}
        self.assertAlmostEqual(rows["IVA por pagar al 24/11/2026"], float(result.net))
        self.assertAlmostEqual(rows["Cierre estimado con lo marcado (1)"], float(result.net + 3200))
        self.assertEqual(book["Por cobrar"]["A2"].value, "Sí")
        self.assertIn("Diferencias con el visor", book.sheetnames)

    @unittest.skipIf(QApplication is None or sys.platform != "win32", "requiere PySide6 en Windows")
    def test_dialog(self):
        from ui.pages import vat_preview as page

        app = QApplication.instance() or QApplication([])
        book, folder = str(self.book()), self.base / "Impuestos"
        ctx = types.SimpleNamespace(rfc=RFC, companies=lambda: [types.SimpleNamespace(rfc=RFC, name=COMPANY)],
                                    workspace=types.SimpleNamespace(cfdi_folder=self.base))
        with mock.patch.object(page, "bank_file", lambda ctx, month: book), mock.patch.object(page, "taxes_folder", lambda rfc: folder), \
                mock.patch.object(page.xml_service, "cache", lambda workspace: xml_review.Cache(self.base / "v.db")), \
                mock.patch.object(page.os, "startfile", create=True) as opened:
            dialog = page.VatPreviewPanel(ctx, UNTIL)
            self.assertFalse(dialog.export.isEnabled())
            dialog._calculate()
            limit = time.monotonic() + 20
            while dialog._loading and time.monotonic() < limit:
                app.processEvents()
                time.sleep(0.01)
            self.assertIsNotNone(dialog.result, dialog.status.text())
            titles = [dialog.tabs.tabText(index) for index in range(dialog.tabs.count())]
            self.assertIn("Por cobrar (1)", titles)
            table = dialog.tabs.widget(titles.index("Por cobrar (1)"))
            table.item(0, 0).setCheckState(Qt.CheckState.Checked)
            self.assertIn("Con lo marcado (1)", dialog.summary.text())
            self.assertEqual(len(vat_preview.load_marks(folder, "2026-11")), 1)
            days = dialog.tabs.widget(1)
            days.horizontalHeader().sectionDoubleClicked.emit(1)
            values = [days.item(index, 1).value for index in range(days.rowCount())]
            self.assertEqual(values, sorted(values))
            dialog._export()
            self.assertTrue(Path(opened.call_args.args[0]).exists())
            dialog.until.setDate(page.QDate(2026, 11, 20))
            self.assertEqual((dialog.result, dialog.tabs.count(), dialog.export.isEnabled()), (None, 0, False))
            dialog.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()

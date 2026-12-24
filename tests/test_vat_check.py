"""«Validar IVA»: Excel de Bancos, cruce con XML y DIOT, y la ventana."""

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
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

from openpyxl import Workbook, load_workbook

from reports import bank_book, tax_sources, vat_check
from tests.test_diot import RFC, U, complement, invoice
from tests.test_taxes import CLIENT, MONTH, declaration, issued

COMPANY = "PRUEBA GOURMET SA DE CV"
HEADER = ["Fecha", "Cuenta", "Nombre", "Póliza", "Referencia", "Descripción", "Saldo inicial", "Debe", "Haber", "Saldo final"]
CREDIT = ("105.1", "IVA ACREEDITABLE PAGADO")
CHARGED = ("205.1", "IVA TRASLADADO(COBRADO)")
RET_IVA = ("205.4", "RETENCION IVA 10.66 % PAGADA")
RET_ISR = ("205.5", "RETENCION ISR 10 % HONORARIOS")
RET_RESICO = ("205.16", "RET ISR 1.25 %")


def folio(text: str, value: str) -> str:
    return text.replace('Version="4.0"', f'Version="4.0" Folio="{value}"', 1)


def move(account, policy, reference, text, debit=0, credit=0, day=datetime(2026, 11, 9)):
    return [day, *account, policy, reference, text, 0, debit, credit, 0]


def bank_file(path: Path, credit, charged, withheld, paid=(), owner="PRUEBA GOURMET") -> Path:
    """Excel de Bancos con sus tres auxiliares y el control de pagos."""

    book = Workbook()
    control = book.active
    control.title = "CFDI Recibidos"
    control.append(["Fecha", "UUID", "Metodo de Pago", "Total MXN", "Estatus SAT", "Fecha Pago", "Pagado", "Fecha CP", "Importe CP"])
    for uuid in paid:
        control.append([datetime(2026, 11, 5), uuid, "PUE", 1160, "VIGENTE", datetime(2026, 11, 9), 1160, None, None])
    for name, rows in (("IVA Acre", credit), ("IVA Tras", charged), ("Ret", withheld)):
        sheet = book.create_sheet(name)
        for row in ([owner], [None], [None], [None], HEADER, *rows):
            sheet.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return path


class BankBookTests(unittest.TestCase):
    def test_finds_the_book_of_the_company(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("COMEDORES/BANCOS/BANCOS 2026 COMEDORES.xlsx", "COMEDORES/BANCOS/BANCOS 2025 COMEDORES.xlsx",
                         "COMEDORES/BANCOS/BANCOS 2026 COMEDORES 2.xlsx", "COMEDORES/BANCOS/~$BANCOS 2026 COMEDORES.xlsx",
                         "COMEDORES/BANCOS/BANCOS 2026 COMEDORES - copia.xlsx", "CIGSA LAGUNA/BANCOS/BANCOS 2026 CIGSA LAGUNA.xlsx",
                         "CIGSA/BANCOS/BANCOS 2026 CIGSA.xlsx"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()

            def find(company, year):
                found = bank_book.find(root, company, year)
                return found.name if found else None

            self.assertEqual(find("COMEDORES INDUSTRIALES SA DE CV", 2026), "BANCOS 2026 COMEDORES.xlsx")
            self.assertEqual(find("COMEDORES INDUSTRIALES SA DE CV", 2025), "BANCOS 2025 COMEDORES.xlsx")
            self.assertEqual(find("COMEDORES INDUSTRIALES SA DE CV", 2027), "BANCOS 2026 COMEDORES.xlsx")
            self.assertEqual(find("Cigsa Laguna, SA de CV".replace(",", ""), 2026), "BANCOS 2026 CIGSA LAGUNA.xlsx")
            self.assertIsNone(find("OTRA SA DE CV", 2026))
            self.assertIsNone(find("", 2026))
            self.assertIsNone(bank_book.find(root / "no existe", "COMEDORES", 2026))


class VatCheckTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        # Emitidos: una PUE (160) y una PPD de octubre cobrada en noviembre en dos parcialidades (320 + 160).
        self.write("Emitidos", "2026-11", U[1], issued(folio(invoice(U[1], CLIENT, "2026-11-05"), "CL1")))
        self.write("Emitidos", "2026-10", U[2], issued(folio(
            invoice(U[2], CLIENT, "2026-10-05", method="PPD", subtotal="3000.00", vat="480.00"), "CL2")))
        for uuid, day, amounts in ((U[3], "2026-11-10", ("2320.00", "2000.00", "320.00")), (U[4], "2026-11-20", ("1160.00", "1000.00", "160.00"))):
            self.write("Emitidos", "2026-11", uuid, issued(complement(uuid, CLIENT, day, U[2], *amounts)))
        # Recibidos: normal, honorarios con retenciones y RESICO.
        self.write("Recibidos", "2026-11", U[8], folio(invoice(U[8], CLIENT, "2026-11-05"), "B8"))
        self.write("Recibidos", "2026-11", U[9], folio(invoice(U[9], "CAHC721020H90", "2026-11-05", isr="100.00", ret_vat="106.67", regime="612"), "H9"))
        self.write("Recibidos", "2026-11", U[10], folio(invoice(U[10], "CAHC721020H91", "2026-11-05", isr="12.50", regime="626"), "R10"))
        self.credit = [move(CREDIT, "E 1", "B8", "PROVEEDOR UNO", 160), move(CREDIT, "E 2", "H9", "PROVEEDOR DOS", 160),
                       move(CREDIT, "T 3", "R10", "PROVEEDOR TRES", 160), move(CREDIT, "E 9", "X", "OTRO MES", 99, day=datetime(2026, 10, 9)),
                       move(CREDIT, "D 1", "", "Cancelacion de Iva", 0, 480)]
        self.charged = [move(CHARGED, "I 1", "CL1", "CLIENTE", 0, 160), move(CHARGED, "I 2", "CL2", "CLIENTE", 0, 480),
                        move(CHARGED, "D 1", "", "Cancelacion de Iva", 640)]
        self.withheld = [move(RET_IVA, "E 2", "H9", "PROVEEDOR DOS", 0, "106.67"), move(RET_ISR, "E 2", "H9", "PROVEEDOR DOS", 0, 100),
                         move(RET_RESICO, "T 3", "R10", "PROVEEDOR TRES", 0, 12.5), move(RET_IVA, "E 7", "", "PAGO SAT", 500, 0)]
        self.paid = (U[8], U[9], U[10])
        self.right = {"iva_cobrado": D(640), "iva_acreditable": D(480), "iva_retenido": D(107), "isr_10": D(100), "isr_resico": D(13)}

    def write(self, side, month, uuid, content):
        path = self.base / side / RFC / month / f"{uuid}.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def book(self, **options):
        return bank_file(self.base / "BANCOS 2026 PRUEBA.xlsx", self.credit, self.charged, self.withheld, self.paid, **options)

    def prepare(self, **options):
        book = str(self.book(**options))
        return vat_check.prepare(self.base, RFC, MONTH, book, self.base / "DIOT", [book], COMPANY)

    def states(self, result):
        return {row.key: row.state for row in result.rows}

    def test_everything_matches_before_filing(self):
        source = self.prepare()
        self.assertEqual(source.ledger.closings, {tax_sources.VAT_CREDIT: 480, tax_sources.VAT_CHARGED: 640})
        result = vat_check.check(source, self.right, today=date(2026, 12, 10))
        self.assertEqual(set(self.states(result).values()), {vat_check.MATCHES}, result.rows)
        self.assertEqual(result.differences, {})  # las dos parcialidades son una sola partida
        net = next(row for row in result.rows if row.key == vat_check.NET)
        self.assertEqual((net.declared, net.ledger, net.app), (160, 160, 160))
        self.assertEqual([text for text in result.pending if "metadata" not in text.lower()], [])
        # El mes en curso siempre avisa.
        self.assertIn("todavía no termina", vat_check.check(source, self.right, today=date(2026, 11, 30)).pending[0])

    def test_differences_are_explained_by_invoice(self):
        self.credit[0] = move(CREDIT, "E 1", "ZZ77", "PROVEEDOR SIN XML", 200)
        self.charged[1] = move(CHARGED, "I 2", "CL2", "CLIENTE", 0, 320)
        self.withheld[0] = move(RET_IVA, "E 2", "H9", "PROVEEDOR DOS", 0, 50)
        source = self.prepare()
        result = vat_check.check(source, {**self.right, "iva_acreditable": D(480)}, today=date(2026, 12, 10))
        rows = {row.key: row for row in result.rows}
        for key, found in result.differences.items():  # las partidas suman la diferencia
            self.assertEqual(sum(item.vat for item in found), rows[key].ledger - rows[key].app, key)
        self.assertEqual(set(result.differences), {vat_check.CHARGED, vat_check.CREDIT, vat_check.VAT_KEPT})
        self.assertEqual(rows[vat_check.CREDIT].state, vat_check.REVIEW)
        text = "\n".join(result.notes)
        self.assertIn("la póliza de cierre canceló 480.00 y los movimientos del mes suman 520.00", text)
        self.assertIn("Lo declarado es el importe del cierre", text)
        self.assertIn("No se encontró", "\n".join(item.detail for item in result.differences[vat_check.CREDIT]))

    def test_pending_diot_is_not_an_error(self):
        self.paid = (U[9], U[10])
        result = vat_check.check(self.prepare(), self.right, today=date(2026, 12, 10))
        self.assertEqual(self.states(result)[vat_check.CREDIT], vat_check.PENDING)
        self.assertTrue(any("por validar en la DIOT" in text for text in result.pending), result.pending)
        self.assertFalse(result.ready)

    def test_isr_declared_in_one_line(self):
        declared = {**self.right, "isr_10": D(113)}
        del declared["isr_resico"]
        result = vat_check.check(self.prepare(), declared, today=date(2026, 12, 10))
        states = self.states(result)
        self.assertEqual((states["isr_10"], states["isr_resico"]), (vat_check.TOGETHER, vat_check.TOGETHER))
        self.assertTrue(any("se declararon juntos 113" in text for text in result.notes))
        states = self.states(vat_check.check(self.prepare(), {**declared, "isr_10": D(150)}))
        self.assertEqual((states["isr_10"], states["isr_resico"]), (vat_check.REVIEW, vat_check.NO_AMOUNT))

    def test_ledger_of_another_company_is_refused(self):
        source = self.prepare(owner="CIGSA LAGUNA")
        self.assertIsNone(source.ledger)
        result = vat_check.check(source, self.right)
        text = "\n".join(result.pending)
        self.assertIn("es de CIGSA LAGUNA, no de PRUEBA GOURMET", text)
        self.assertIn("No hay auxiliares", text)
        self.assertFalse(result.ready)

    def test_presented_and_excel(self):
        presented = declaration()  # cobrado 640, acreditable 160, retenido 107 y sin ISR
        source = self.prepare()
        result = vat_check.check(source, vat_check.declared_amounts(presented), presented, date(2026, 12, 20))
        states = self.states(result)
        self.assertEqual((states[vat_check.CHARGED], states[vat_check.CREDIT], states[vat_check.ISR_TEN]),
                         (vat_check.MATCHES, vat_check.REVIEW, vat_check.NO_AMOUNT))
        book = load_workbook(vat_check.write_excel(result, source, self.base / "salida" / "v.xlsx"))
        self.assertEqual(book.sheetnames, ["Validar IVA", "Qué revisar"])
        rows = list(book["Validar IVA"].iter_rows(min_row=2, values_only=True))
        self.assertEqual(rows[1], ("IVA acreditable (pagado)", 160, 480, 480, -320, -320, vat_check.REVIEW))  # sin fila vacía

    def test_resico_without_withholding(self):
        self.write("Recibidos", "2026-11", U[10], folio(invoice(U[10], "CAHC721020H91", "2026-11-05", regime="626"), "R10"))
        source = self.prepare()
        result = vat_check.check(source, self.right, today=date(2026, 12, 10))
        self.assertEqual([(row.cfdi.folio, row.missing) for row in result.resico], [("R10", D("12.50"))])
        self.assertTrue(any("faltó retener 12.50" in text for text in result.pending), result.pending)
        book = load_workbook(vat_check.write_excel(result, source, self.base / "v.xlsx"))
        self.assertEqual(book["RESICO por revisar"].max_row, 2)

    def test_draft(self):
        vat_check.save_draft(self.base, MONTH, {"iva_cobrado": D("1234.5")})
        self.assertEqual(vat_check.load_draft(self.base, MONTH), {"iva_cobrado": D("1234.5")})
        self.assertEqual(vat_check.load_draft(self.base, "2026-12"), {})

    @unittest.skipIf(QApplication is None or sys.platform != "win32", "requiere PySide6 en Windows")
    def test_dialog(self):
        from ui.pages import vat_check as page

        app = QApplication.instance() or QApplication([])
        book, folder = str(self.book()), self.base / "Impuestos"
        config: dict = {}
        ctx = types.SimpleNamespace(
            rfc=RFC, companies=lambda: [types.SimpleNamespace(rfc=RFC, name=COMPANY)],
            workspace=types.SimpleNamespace(cfdi_folder=self.base, read_config=lambda: dict(config), write_config=config.update))
        with mock.patch.object(page, "bank_file", lambda ctx, month: book), mock.patch.object(page, "taxes_folder", lambda rfc: folder), \
                mock.patch("ui.pages.taxes.taxes_folder", lambda rfc: folder), \
                mock.patch.object(page, "diot_folder", lambda rfc: self.base / "DIOT"), \
                mock.patch("ui.pages.taxes.tax_return.read_return", lambda name: declaration()), \
                mock.patch.object(page.xml_service, "review"), \
                mock.patch.object(page.xml_review, "of_worksheet"), \
                mock.patch.object(page.xml_review, "warning", return_value="2 factura(s) por corregir"), \
                mock.patch.object(page.os, "startfile", create=True) as opened:
            dialog = page.VatCheckDialog(ctx, MONTH)
            self.assertEqual((dialog.month.currentText(), dialog.year.currentText(), dialog.mode.currentText()),
                             ("Noviembre", "2026", page.BEFORE))
            self.assertIn("BANCOS 2026 PRUEBA.xlsx", dialog.books_label.text())
            dialog._validate()
            limit = time.monotonic() + 20
            while dialog._loading and time.monotonic() < limit:
                app.processEvents()
                time.sleep(0.01)
            self.assertIsNotNone(dialog.result, dialog.status.text())
            self.assertEqual(self.states(dialog.result)["iva_cobrado"], vat_check.NO_AMOUNT)
            self.assertIn("2 factura(s) por corregir", dialog.result.pending)

            # Antes de presentar: se escribe el importe y se guarda.
            dialog.table.item(0, page.AMOUNT).setText("640")
            self.assertEqual(self.states(dialog.result)["iva_cobrado"], vat_check.MATCHES)
            self.assertEqual(vat_check.load_draft(folder, MONTH), {"iva_cobrado": D("640.00")})
            dialog.table.item(1, page.AMOUNT).setText("abc")
            self.assertIn("no es un importe", dialog.status.text())
            self.assertEqual(vat_check.load_draft(folder, MONTH), {"iva_cobrado": D("640.00")})

            # Con el PDF cambia a lo presentado, sin volver a leer.
            dialog.load_returns(["uno.pdf"])
            self.assertEqual(dialog.mode.currentText(), page.PRESENTED)
            self.assertEqual(dialog.table.item(1, page.AMOUNT).text(), "160.00")
            dialog._export()
            self.assertTrue(Path(opened.call_args.args[0]).exists())

            # Otro mes: se olvida lo calculado.
            dialog.month.setCurrentIndex(9)
            self.assertEqual((dialog.month_key(), dialog.result, dialog.table.rowCount()), ("2026-10", None, 0))
            dialog.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()

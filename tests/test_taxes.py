"""Cédula de impuestos, lectura de la declaración y comparativa."""

from __future__ import annotations

import os
import sys
import tempfile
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

from reports import diot, tax_return, tax_sources, taxes
from tests.test_diot import PAD, RFC, U, complement, invoice

MONTH = "2026-11"
CLIENT = "BBB010101BBB"

HEAD = """Declaración Provisional o Definitiva de Impuestos Federales
{section}
RFC: {rfc}
Denominación o razón social: EMPRESA
Tipo de declaración: {kind}
Periodicidad: Mensual Período de la declaración: Noviembre
Ejercicio: 2026 Fecha y hora de presentación: {presented}
Medio de presentación: Internet Vencimiento Obligación: 24/12/2026
Versión: 24.0.0 Número de operación: {operation}
Hoja 1 de 9
"""
VAT_1 = """VALOR DE LOS ACTOS O ACTIVIDADES
GRAVADOS A LA TASA DEL 16%
{base}
SUMA DE FACTURAS EMITIDAS DE TIPO INGRESO DEL MES
NOVIEMBRE 0 1 1,000 0
BASE IVA 16% DE FACTURAS EMITIDAS DE TIPO INGRESO 1,000
IVA 16% DE FACTURAS EMITIDAS DE TIPO INGRESO 160
SUMA DE FACTURAS EMITIDAS DE TIPO PAGO DEL MES
NOVIEMBRE 1 2 3,000 480
BASE IVA 16% DE FACTURAS EMITIDAS DE TIPO PAGO 3,000
IVA 16% DE FACTURAS EMITIDAS DE TIPO PAGO 480
IVA A CARGO A LA TASA DEL 16% {vat}
TOTAL DE LOS ACTOS O ACTIVIDADES"""
VAT_2 = """PAGADOS A LA TASA DEL 16% DE IVA 1,000
BASE IVA 16% DE FACTURA RECIBIDAS DE TIPO INGRESO 1,000
BASE IVA 16% DE FACTURAS RECIBIDAS DE TIPO PAGO 0
TOTAL DE IVA ACREDITABLE 160
IMPUESTO A CARGO {net}
"""
WAGES = """NÚMERO DE TRABAJADORES POR SUELDOS 2
PAGOS DE SUELDOS 9,000
PAGOS EXENTOS DE SUELDOS 500
ISR RETENIDO POR SUELDOS DE ACUERDO A LOS REGISTROS DEL CONTRIBUYENTE 700
"""
SHORT = """DECLARACIÓN PROVISIONAL O DEFINITIVA DE IMPUESTOS FEDERALES
RFC {rfc}
TIPO DE DECLARACIÓN NORMAL
EJERCICIO 2026 PERIODO Noviembre
FECHA Y HORA DE PRESENTACIÓN 17/12/2026 12:00
NÚMERO DE OPERACIÓN 555
R14 ISR RETENCIONES POR SERVICIOS PROFESIONALES
A CARGO 100
CANTIDAD A PAGAR 100
"""


def page(section, body, after=False, **values):
    """Hoja de la declaración; con after=True el encabezado va al final, como en las de enero a abril."""

    head = HEAD.format(section=section, **{"rfc": RFC, "kind": "Normal", "presented": "16/12/2026 11:00", "operation": "111", **values})
    return body + head if after else head + body


def declaration(base="4,000", vat="640", net="480", after=False, **values):
    return tax_return.parse_return([
        page("ISR retenciones por salarios", WAGES, after, **values),
        page("Impuesto al Valor Agregado. Personas morales", VAT_1.format(base=base, vat=vat) + "\n", after, **values),
        page("Impuesto al Valor Agregado. Personas morales", VAT_2.format(net=net), after, **values),
        page("IVA retenciones", "Total 1,000 160 107 0 0\nA CARGO 107\n", after, **values),
    ])


class TaxReturnTests(unittest.TestCase):
    def test_full_return(self):
        for after in (False, True):
            with self.subTest(after=after):
                item = declaration(after=after)
                self.assertEqual((item.rfc, item.month, item.kind, item.operation), (RFC, MONTH, "Normal", "111"))
                self.assertEqual(item.presented, "2026-12-16T11:00")
                self.assertEqual(item.sections, ["ISR sueldos", "IVA", "IVA retenciones"])
                # El renglón «TOTAL DE LOS ACTOS… PAGADOS» está cortado entre dos hojas.
                self.assertEqual([item.get(key) for key in ("cobrado_16", "iva_cobrado", "pagado_16", "iva_acreditable", "iva_a_cargo")],
                                 [4000, 640, 1000, 160, 480])
                self.assertEqual([item.get(key) for key in ("trabajadores", "sueldos", "sueldos_exentos", "isr_sueldos", "iva_retenido")],
                                 [2, 9000, 500, 700, 107])
                self.assertEqual(item.prefilled["cobrado_16"], ["1000", "3000"])
                self.assertEqual(item.prefilled["iva_cobrado"], ["160", "480"])
                self.assertEqual(item.sat("pagado_16"), 1000)
                self.assertIsNone(item.sat("pagado_8"))
                self.assertEqual(item.counts["emitidas"], [1, 2])

    def test_short_return(self):
        item = tax_return.parse_return([SHORT.format(rfc=RFC)])
        self.assertEqual((item.month, item.operation, item.declared), (MONTH, "555", {"isr_honorarios": "100"}))

    def test_rejects_other_documents(self):
        for text, reason in (("ACUSE DE RECIBO", "acuse"), ("INFORMACIÓN REGISTRADA DE PAGOS DE CONTRIBUCIONES FEDERALES", "acuse"),
                             ("Factura", "No es una declaración"), ("", "No es una declaración")):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                tax_return.parse_return([text])
        with self.assertRaisesRegex(ValueError, "No se pudo leer"):
            tax_return.parse_return([page("Impuesto al Valor Agregado. Personas morales", "IVA A CARGO\n")])

    def test_last_return_wins_by_tax(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            first = declaration()
            second = tax_return.parse_return([page(
                "Impuesto al Valor Agregado. Personas morales", VAT_1.format(base="5,000", vat="800") + "\n" + VAT_2.format(net="640"),
                kind="Complementaria", presented="20/12/2026 09:00", operation="222")])
            for item in (second, first, tax_return.parse_return([SHORT.format(rfc=RFC)]), first):
                tax_return.save_return(item, folder)
            items = tax_return.load_returns(folder, MONTH)
            self.assertEqual([item.operation for item in items], ["111", "555", "222"])
            last = tax_return.merged(items)
            self.assertEqual([last.get(key) for key in ("iva_cobrado", "isr_sueldos", "isr_honorarios")], [800, 700, 100])
            tax_return.remove_returns(folder, MONTH)
            self.assertIsNone(tax_return.merged(tax_return.load_returns(folder, MONTH)))


def issued(text: str) -> str:
    """El mismo CFDI, pero emitido por la empresa al cliente."""

    text = text.replace(f'Rfc="{CLIENT}"', 'Rfc="X"').replace(f'Rfc="{RFC}"', f'Rfc="{CLIENT}"')
    return text.replace('Rfc="X"', f'Rfc="{RFC}"')


def payroll(uuid, paid, worker, total, exempt, withheld, returned="0"):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:nomina12="http://www.sat.gob.mx/nomina12"
 xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="4.0" Fecha="{paid}T10:00:00" TipoDeComprobante="N">
 <cfdi:Emisor Rfc="{RFC}"/><cfdi:Receptor Rfc="{worker}"/>
 <cfdi:Complemento><nomina12:Nomina FechaPago="{paid}" TotalPercepciones="{total}">
  <nomina12:Percepciones TotalExento="{exempt}"/>
  <nomina12:Deducciones><nomina12:Deduccion TipoDeduccion="002" Importe="{withheld}"/>
   <nomina12:Deduccion TipoDeduccion="001" Importe="55"/></nomina12:Deducciones>
  <nomina12:OtrosPagos><nomina12:OtroPago TipoOtroPago="001" Importe="{returned}"/></nomina12:OtrosPagos>
 </nomina12:Nomina><tfd:TimbreFiscalDigital UUID="{uuid}"/></cfdi:Complemento>
</cfdi:Comprobante>{PAD}"""


def ledger_book(path, accounts):
    """Auxiliar como el de Microsip: cuenta, renglones con fecha y total."""

    book = Workbook()
    sheet = book.active
    sheet.append(["EMPRESA"])
    sheet.append(["Cuenta", "Nombre", "Póliza", "Concepto", "Debe", "Haber", "Saldo final"])
    for number, name, rows in accounts:
        sheet.append([number, name, None, None, 99999, 99999, 0])
        for day, policy, text, debit, credit in rows:
            sheet.append([day, None, policy, text, debit, credit, 0])
    book.save(path)
    return path


class SourcesTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)

    def view(self, rfc=RFC, name="DetalleMensual.{}..2026.xlsx"):
        book = Workbook()
        sheet = book.active
        sheet.title = "DetalleMensual"
        sheet.append(["RFC", rfc])
        sheet.append(["Concepto", "Total", "Octubre", "Noviembre", "Diciembre"])
        for row in (["Número de trabajadores por sueldos", 3, 3, 2, 0], ["Pagos de sueldos", "18,000", "9,000", "9,000.40", 0],
                    ["Pagos exentos de sueldos", 1, 1, 500, 0], ["Total ISR retenido por sueldos", 1, 1, "700", 0]):
            sheet.append(row)
        path = self.base / name.format(rfc)
        book.save(path)
        return path

    def test_payroll_view(self):
        path = self.view()
        self.assertEqual(tax_sources.read_payroll_view(path, RFC, MONTH), tax_sources.PayrollView(2, D("9000.40"), D("500.00"), D("700.00")))
        self.assertIsNone(tax_sources.read_payroll_view(path, RFC, "2026-12"))
        self.assertEqual(tax_sources.find_payroll_view(self.base, RFC, 2026), path)
        self.assertIsNone(tax_sources.find_payroll_view(self.base, RFC, 2027))
        with self.assertRaisesRegex(ValueError, "no es de"):
            tax_sources.read_payroll_view(path, "ZZZ010101ZZZ", MONTH)
        with self.assertRaisesRegex(ValueError, "es de 2026"):
            tax_sources.read_payroll_view(path, RFC, "2027-01")

    def test_account_names(self):
        kinds = {
            "IVA ACREEDITABLE PAGADO": tax_sources.VAT_CREDIT, "IVA TRASLADADO(COBRADO)": tax_sources.VAT_CHARGED,
            "IVA ACREDITABLE PENDIENTE DE PAGO": None, "IVA TRASLADADO NO COBRADO PTE": None,
            "RETENCION IVA 10.66 % PAGADA": tax_sources.VAT_WITHHELD, "RETENCION IVA 10.66 % PTE PAG": None,
            "RETENCION ISR 10 % HONORARIOS PAGADA": tax_sources.ISR_FEES, "RET DE ISR 1.25 % PF PAGADA": tax_sources.ISR_RESICO,
            "RETENCION ISR SUELDOS Y SALARIOS": tax_sources.ISR_WAGES, "BANCOS": None,
        }
        for name, kind in kinds.items():
            with self.subTest(name=name):
                self.assertEqual(tax_sources.account_kind("205.9", name), kind)

    def test_ledger_counts_each_account_once(self):
        rows = [(datetime(2026, 11, 3), "E 1", "UNO", 100, 0), (datetime(2026, 10, 3), "E 2", "OTRO MES", 50, 0)]
        one = ledger_book(self.base / "a.xlsx", [("105.1", "IVA ACREDITABLE PAGADO", rows)])
        two = ledger_book(self.base / "b.xlsx", [
            ("105.1", "IVA ACREDITABLE PAGADO", rows + [(datetime(2026, 11, 4), "E 3", "DOS", 25, 0)]),
            ("205.4", "RETENCION IVA 10.66 % PAGADA", [(datetime(2026, 10, 1), "D 1", "X", 0, 10)]),
        ])
        ledger = tax_sources.read_ledger([one, two], MONTH)
        self.assertEqual(ledger.totals, {tax_sources.VAT_CREDIT: 125, tax_sources.VAT_WITHHELD: 0})
        self.assertEqual(tax_sources.read_ledger([one, two], "2026-09").totals, {})
        with self.assertRaisesRegex(ValueError, "Mayores y auxiliares"):
            tax_sources.read_ledger([self.view()], MONTH)


class TaxesTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        # Emitidos: una PUE, dos complementos de noviembre (uno timbrado en diciembre) y uno cancelado.
        self.write("Emitidos", "2026-11", U[1], issued(invoice(U[1], CLIENT, "2026-11-05")))
        self.write("Emitidos", "2026-11", U[2], issued(complement(U[2], CLIENT, "2026-11-10", U[15], "2320.00", "2000.00", "320.00")))
        late = issued(complement(U[3], CLIENT, "2026-11-20", U[16], "1160.00", "1000.00", "160.00"))
        self.write("Emitidos", "2026-12", U[3], late.replace('Fecha="2026-11-20', 'Fecha="2026-12-18'))
        self.write("Emitidos", "2026-11", U[4], issued(complement(U[4], CLIENT, "2026-11-12", U[17], "580.00", "500.00", "80.00")))
        self.write("Emitidos", "2026-11", U[5], payroll(U[5], "2026-11-15", "TRA010101AAA", "5000", "500", "400", "50"))
        self.write("Emitidos", "2026-10", U[6], payroll(U[6], "2026-11-01", "TRB010101AAA", "4000.40", "0", "350"))
        self.write("Emitidos", "2026-11", U[7], payroll(U[7], "2026-12-01", "TRC010101AAA", "4000", "0", "300"))
        # Recibidos: normal, honorarios, RESICO y arrendamiento.
        self.write("Recibidos", "2026-11", U[8], invoice(U[8], CLIENT, "2026-11-05"))
        self.write("Recibidos", "2026-11", U[9], invoice(U[9], "CAHC721020H90", "2026-11-07", isr="100.00", ret_vat="106.67", regime="612"))
        self.write("Recibidos", "2026-11", U[10], invoice(U[10], "CAHC721020H91", "2026-11-08", isr="12.50", regime="626"))
        self.write("Recibidos", "2026-11", U[11], invoice(U[11], "DDDD010101DDD", "2026-11-08", isr="100.00", regime="606"))
        self.metadata = {uuid: {"Estatus": "1"} for uuid in U}
        self.metadata[U[4]] = {"Estatus": "0", "FechaCancelacion": "2026-12-15 17:33:55"}

    def write(self, side, month, uuid, content):
        path = self.base / side / RFC / month / f"{uuid}.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def build(self, view=None, ledger=None, metadata=None):
        received, _ = diot.collect(self.base / "Recibidos" / RFC, RFC, workers=2)
        sheet = diot.build(received, RFC, MONTH)
        sheet.received = received
        cfdis, receipts = taxes.collect_issued(self.base / "Emitidos" / RFC, RFC, MONTH, workers=2)
        return taxes.build(sheet, cfdis, receipts, self.metadata if metadata is None else metadata, view, ledger)

    def test_amounts_by_payment_date(self):
        result = self.build()
        amounts = {line.key: line.amount for line in result.lines if line.key}
        self.assertEqual([amounts[key] for key in ("cobrado_16", "iva_cobrado")], [4000, 640])  # sin el cancelado
        self.assertEqual([amounts[key] for key in ("pagado_16", "iva_acreditable", "iva_a_cargo")], [4000, 640, 0])
        self.assertEqual(amounts["iva_retenido"], 107)
        self.assertEqual(amounts["isr_retenido"], 213)  # 212.50 a pesos
        groups = {line.concept: line.xml for line in result.lines if line.section == "ISR retenciones"}
        self.assertEqual((groups["Servicios profesionales (10%)"], groups["Arrendamiento (10%)"], groups[taxes.RESICO]),
                         (D("100.00"), D("100.00"), D("12.50")))
        # El recibo timbrado en octubre y pagado en noviembre entra; el pagado en diciembre, no.
        self.assertEqual([amounts[key] for key in ("trabajadores", "sueldos", "sueldos_exentos", "isr_sueldos")], [2, 9000, 500, 700])

    def test_warnings(self):
        text = "\n".join(self.build().warnings)
        self.assertIn("está cancelado desde el 2026-12-15 17:33", text)
        self.assertIn("IVA 80.00", text)
        self.assertNotIn("Sin metadata", text)
        self.assertIn("Sin metadata", "\n".join(self.build(metadata={}).warnings))
        # Sustituido: ya no se avisa. Repetido: sí.
        again = issued(complement(U[12], CLIENT, "2026-11-12", U[17], "580.00", "500.00", "80.00"))
        self.write("Emitidos", "2026-11", U[12], again)
        self.assertNotIn("está cancelado", "\n".join(self.build().warnings))
        self.write("Emitidos", "2026-11", U[13], again.replace(U[12], U[13]))
        self.assertIn("mismas facturas con los mismos importes", "\n".join(self.build().warnings))
        # Timbrado en noviembre con fecha de pago de agosto.
        old = issued(complement(U[14], CLIENT, "2026-08-18", U[18], "116.00", "100.00", "16.00"))
        self.write("Emitidos", "2026-11", U[14], old.replace('Fecha="2026-08-18', 'Fecha="2026-11-18'))
        self.assertIn("pago 18/08/2026", "\n".join(self.build().warnings))

    def test_compare_with_presented(self):
        result = self.build()
        checks, notes = taxes.compare(result, declaration())
        by_key = {check.concept: check for check in checks}
        self.assertEqual(by_key["IVA a cargo"].difference, 0)
        self.assertEqual(by_key["IVA retenido a enterar"].difference, 0)
        self.assertEqual(by_key["ISR retenido por sueldos"].difference, 0)
        self.assertIsNone(by_key["ISR retenido a enterar"].declared)
        self.assertTrue(any("no hay declaración cargada" in note and "213" in note for note in notes))

        # Declarado con el complemento que después se canceló.
        _, notes = taxes.compare(result, declaration("4,500", "720", "560"))
        self.assertTrue(any("80 declarados de más" in note and "cancelado el 2026-12-15" in note for note in notes), notes)
        # Declarado sin el que se timbró después de presentar.
        _, notes = taxes.compare(result, declaration("3,000", "480", "320"))
        self.assertTrue(any("160 que faltan" in note and "18/12/2026" in note for note in notes), notes)
        # Nada lo explica.
        _, notes = taxes.compare(result, declaration("9,000", "1,440", "1,280"))
        self.assertTrue(any("sin un comprobante que la explique" in note for note in notes), notes)

    def test_compare_finds_payment_of_other_month(self):
        old = issued(complement(U[14], CLIENT, "2026-06-18", U[18], "1450.00", "1250.00", "200.00"))
        self.write("Emitidos", "2026-11", U[14], old.replace('Fecha="2026-06-18', 'Fecha="2026-11-18'))
        _, notes = taxes.compare(self.build(), declaration("5,250", "840", "680"))
        self.assertTrue(any("fecha de pago 18/06/2026" in note and "junio 2026" in note for note in notes), notes)

    def test_credit_against_ledger(self):
        def with_folio(text, folio):
            return text.replace('Version="4.0"', f'Version="4.0" Folio="{folio}"', 1)

        self.write("Recibidos", "2026-11", U[8], with_folio(invoice(U[8], CLIENT, "2026-11-05"), "A382"))
        self.write("Recibidos", "2026-12", U[12], with_folio(invoice(U[12], CLIENT, "2026-12-02", subtotal="300.00", vat="48.00"), "A990"))
        movement = lambda policy, text, debit: tax_sources.Movement(  # noqa: E731
            "105.1", "IVA", date(2026, 11, 9), policy, text, D(debit), D("0"))
        ledger = tax_sources.Ledger({tax_sources.VAT_CREDIT: D("527.98")}, {tax_sources.VAT_CREDIT: [
            movement("E 1", "PROVEEDOR UNO-A382 CITRA", "100.00"), movement("E 2", "PROVEEDOR UNO-A382 POPULAR", "59.98"),  # en dos pólizas
            movement("E 3", "SIN FOLIO", "160.00"), movement("E 4", "SIN FOLIO", "160.00"),
            movement("E 5", "PROVEEDOR UNO-A990", "48.00"),  # factura de diciembre
        ]})
        result = self.build(ledger=ledger)
        found = {item.side: item for item in result.mismatches}
        self.assertEqual(len(result.mismatches), 3)
        self.assertIn("en la DIOT entra en diciembre 2026", found[taxes.ONLY_BOOKS].detail)
        self.assertEqual(found[taxes.ONLY_DIOT].vat, D("-160.00"))
        self.assertEqual(found[taxes.CENTS].vat, D("-0.02"))
        # Las partidas suman la diferencia.
        line = next(line for line in result.lines if line.key == "iva_acreditable")
        self.assertEqual(sum(item.vat for item in result.mismatches), line.difference)

    def test_excel(self):
        view = tax_sources.PayrollView(2, D("9000.40"), D("500.00"), D("700.00"))
        path = taxes.write_excel(self.build(view=view), self.base / "salida" / "Impuestos.xlsx", declaration())
        book = load_workbook(path)
        self.assertEqual(book.sheetnames, ["Para la declaración", "Contra lo presentado", "Qué explica la diferencia", "Avisos",
                                           "IVA cobrado", "Retenciones", "Nómina"])
        rows = {(row[0], row[1]): row[2:7] for row in book["Para la declaración"].iter_rows(min_row=2, values_only=True)}
        self.assertEqual(rows["ISR retenciones por salarios", "ISR retenido por sueldos"], (700, 700, 700, None, 0))
        self.assertEqual(book["Nómina"].max_row, 3)
        self.assertEqual(book["IVA cobrado"].max_row, 5)

    def test_prepare_reports_bad_sources(self):
        result = taxes.prepare(self.base, RFC, MONTH, view_file=self.base / "no.xlsx", ledger_files=[str(self.base / "no.xlsx")])
        text = "\n".join(result.warnings)
        self.assertIn("Visor de nóminas:", text)
        self.assertIn("Auxiliares:", text)
        self.assertEqual(result.amount("isr_sueldos"), 700)

    @unittest.skipIf(QApplication is None or sys.platform != "win32", "requiere PySide6 en Windows")
    def test_page(self):
        from ui.pages import taxes as page_module

        app = QApplication.instance() or QApplication([])
        config: dict = {}
        workspace = types.SimpleNamespace(read_config=lambda: dict(config), cfdi_folder=self.base,
                                          write_config=lambda data: (config.clear(), config.update(data)))
        returns = {"uno.pdf": declaration(), "otra.pdf": declaration(rfc="ZZZ010101ZZZ")}
        with mock.patch.object(page_module, "taxes_folder", lambda rfc: self.base / "Impuestos" / rfc), \
                mock.patch.object(page_module, "default_view", lambda rfc, month: ""), \
                mock.patch.object(page_module.tax_return, "read_return", lambda name: returns[name]), \
                mock.patch.object(page_module.QMessageBox, "warning") as warning:
            page = page_module.TaxesPage(types.SimpleNamespace(rfc=RFC, workspace=workspace), None)
            if page.month.findData(MONTH) < 0:
                page.month.addItem(MONTH, MONTH)
            page.month.setCurrentIndex(page.month.findData(MONTH))
            page.load_returns(["uno.pdf", "otra.pdf"])
            self.assertIn("ZZZ010101ZZZ", warning.call_args.args[2])
            self.assertIn("16/12/2026", page.return_label.text())
            self.assertFalse(page.export.isEnabled())
            page.taxes = self.build()
            page.refresh()
            self.assertEqual(page.lines.rowCount(), len(page.taxes.lines))
            self.assertGreater(page.checks.rowCount(), 10)
            self.assertIn("no hay declaración cargada", page.notes.text())
            self.assertTrue(page.export.isEnabled())
            page._remember("auxiliares", ["x.xlsx"])  # otro archivo: hay que volver a calcular
            self.assertIsNone(page.taxes)
            self.assertEqual((page.books_label.text(), page.lines.rowCount()), ("x.xlsx", 0))
            page.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()

"""Reporte DIOT."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

from reports import diot

RFC = "AAA010101AAA"
PAD = "<!-- " + "x" * 700 + " -->"


def invoice(uuid, issuer, fecha, method="PUE", kind="I", subtotal="1000.00", vat="160.00",
            isr=None, ret_vat=None, regime="601", key="01010101", rate="0.160000"):
    withholdings = ""
    total = Decimal(subtotal) + Decimal(vat)
    if isr or ret_vat:
        items = ""
        if isr:
            items += f'<cfdi:Retencion Impuesto="001" Importe="{isr}"/>'
            total -= Decimal(isr)
        if ret_vat:
            items += f'<cfdi:Retencion Impuesto="002" Importe="{ret_vat}"/>'
            total -= Decimal(ret_vat)
        withholdings = f"<cfdi:Retenciones>{items}</cfdi:Retenciones>"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital"
 Version="4.0" Fecha="{fecha}T10:00:00" SubTotal="{subtotal}" Total="{total}" Moneda="MXN"
 TipoDeComprobante="{kind}" MetodoPago="{method}">
 <cfdi:Emisor Rfc="{issuer}" Nombre="PROVEEDOR {issuer}" RegimenFiscal="{regime}"/>
 <cfdi:Receptor Rfc="{RFC}" Nombre="EMPRESA"/>
 <cfdi:Conceptos>
  <cfdi:Concepto ClaveProdServ="{key}" Importe="{subtotal}" ObjetoImp="02">
   <cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Base="{subtotal}" Impuesto="002" TipoFactor="Tasa" TasaOCuota="{rate}" Importe="{vat}"/></cfdi:Traslados></cfdi:Impuestos>
  </cfdi:Concepto>
 </cfdi:Conceptos>
 <cfdi:Impuestos>{withholdings}<cfdi:Traslados><cfdi:Traslado Base="{subtotal}" Impuesto="002" TipoFactor="Tasa" TasaOCuota="{rate}" Importe="{vat}"/></cfdi:Traslados></cfdi:Impuestos>
 <cfdi:Complemento><tfd:TimbreFiscalDigital UUID="{uuid}"/></cfdi:Complemento>
</cfdi:Comprobante>{PAD}"""


def complement(uuid, issuer, paid, document, amount, base, vat):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:pago20="http://www.sat.gob.mx/Pagos20"
 xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="4.0" Fecha="{paid}T12:00:00" SubTotal="0" Total="0"
 Moneda="XXX" TipoDeComprobante="P">
 <cfdi:Emisor Rfc="{issuer}" Nombre="PROVEEDOR {issuer}" RegimenFiscal="601"/>
 <cfdi:Receptor Rfc="{RFC}" Nombre="EMPRESA"/>
 <cfdi:Complemento>
  <pago20:Pagos Version="2.0">
   <pago20:Pago FechaPago="{paid}T00:00:00" MonedaP="MXN" TipoCambioP="1" Monto="{amount}">
    <pago20:DoctoRelacionado IdDocumento="{document}" MonedaDR="MXN" EquivalenciaDR="1" ImpPagado="{amount}" ObjetoImpDR="02">
     <pago20:ImpuestosDR><pago20:TrasladosDR><pago20:TrasladoDR BaseDR="{base}" ImpuestoDR="002" TipoFactorDR="Tasa" TasaOCuotaDR="0.160000" ImporteDR="{vat}"/></pago20:TrasladosDR></pago20:ImpuestosDR>
    </pago20:DoctoRelacionado>
   </pago20:Pago>
  </pago20:Pagos>
  <tfd:TimbreFiscalDigital UUID="{uuid}"/>
 </cfdi:Complemento>
</cfdi:Comprobante>{PAD}"""


U = [f"00000000-0000-0000-0000-{index:012d}" for index in range(20)]


class DiotTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        self.folder = self.base / "Recibidos" / RFC
        self.write("2026-11", U[1], invoice(U[1], "BBB010101BBB", "2026-11-05"))
        self.write("2026-11", U[2], invoice(U[2], "BBB010101BBB", "2026-11-06", subtotal="500.00", vat="80.00"))
        self.write("2026-11", U[3], invoice(U[3], "CAHC721020H90", "2026-11-07", isr="100.00", ret_vat="106.67", regime="612"))
        self.write("2026-11", U[4], invoice(U[4], "DDD010101DDD", "2026-11-08", isr="100.00", regime="606"))
        self.write("2026-10", U[5], invoice(U[5], "EEE010101EEE", "2026-10-20", method="PPD", subtotal="2000.00", vat="320.00"))
        self.write("2026-11", U[6], complement(U[6], "EEE010101EEE", "2026-11-15", U[5], "1160.00", "1000.00", "160.00"))
        self.write("2026-11", U[7], invoice(U[7], "BBB010101BBB", "2026-11-20", kind="E", subtotal="100.00", vat="16.00"))
        self.write("2026-11", U[8], invoice(U[8], "BBB010101BBB", "2026-11-21", subtotal="300.00", vat="0.00", rate="0.000000"))
        self.write("2026-12", U[9], invoice(U[9], "BBB010101BBB", "2026-12-01"))
        self.write("2026-11", U[10], invoice(U[10], "FFF010101FFF", "2026-11-25"))

    def write(self, month, uuid, content):
        path = self.folder / month / f"{uuid}.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def build(self, month="2026-11", **options):
        cfdis, _ = diot.collect(self.folder, RFC, workers=2)
        return diot.build(cfdis, RFC, month, **options)

    def rows(self, sheet):
        rows, _ = diot.diot_rows(sheet.included)
        return {(row.rfc, row.fields[1]): row.fields for row in rows}

    def entry(self, sheet, uuid):
        return next(entry for entry in sheet.entries if entry.invoice == uuid)

    def test_from_xml(self):
        sheet = self.build(statuses={U[10]: "0"})
        self.assertEqual((sheet.source, sheet.pending), ("XML", []))
        rows = self.rows(sheet)
        bbb = rows["BBB010101BBB", "85"]
        self.assertEqual(len(bbb), 54)
        self.assertEqual((bbb[0], bbb[11], bbb[12], bbb[21], bbb[50], bbb[53]), ("04", "1500", "100", "224", "300", "01"))
        honorarios = rows["CAHC721020H90", "03"]
        self.assertEqual((honorarios[11], honorarios[21], honorarios[47]), ("1000", "160", "107"))
        self.assertIn(("DDD010101DDD", "06"), rows)
        ppd = rows["EEE010101EEE", "85"]
        self.assertEqual((ppd[11], ppd[21]), ("1000", "160"))
        self.assertNotIn(("FFF010101FFF", "85"), rows)  # cancelada
        self.assertEqual(diot.batch_line(bbb).count("|"), 53)

    def control_book(self, cp=True):
        path = self.base / "bancos.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "CFDI Microsip"
        sheet.append(["Reporte"])
        sheet.append(["Fecha", "UUID", "Metodo de Pago", "Total MXN", "Estatus SAT", "Fecha Pago", "Pagado", "Fecha CP", "Importe CP"])
        paid = datetime(2026, 11, 15)
        sheet.append([datetime(2026, 11, 5), U[1], "PUE", 1160, "VIGENTE", datetime(2026, 11, 10), 1160, None, 0])
        sheet.append([datetime(2026, 11, 6), U[2], "PUE", 580, "VIGENTE", None, 0, None, 0])  # sin pago
        sheet.append([datetime(2026, 12, 1), U[9], "PUE", 1160, "VIGENTE", datetime(2026, 11, 28), 1160, None, 0])  # anticipo
        sheet.append([datetime(2026, 10, 20), U[5], "PPD", 2320, "VIGENTE", paid, 1160, paid if cp else None, 1160 if cp else 0])
        book.save(path)
        return diot.read_payment_control(path)

    def test_payment_control(self):
        sheet = self.build(control=self.control_book())
        self.assertEqual(sheet.source, "Control de pagos")
        self.assertIs(self.entry(sheet, U[1]).enters, True)
        unpaid = self.entry(sheet, U[2])
        self.assertIsNone(unpaid.enters)
        self.assertEqual(unpaid.category, "PUE sin pago registrado")
        self.assertIn(U[3], [entry.invoice for entry in sheet.pending])  # ni siquiera está en el control
        self.assertFalse(any(entry.invoice == U[9] for entry in sheet.entries))  # anticipo: entra en diciembre
        rows = self.rows(sheet)
        self.assertEqual((rows["BBB010101BBB", "85"][11], rows["BBB010101BBB", "85"][21]), ("1000", "144"))
        self.assertEqual((rows["EEE010101EEE", "85"][11], rows["EEE010101EEE", "85"][21]), ("1000", "160"))
        december = self.build(month="2026-12", control=self.control_book())
        self.assertIs(self.entry(december, U[9]).enters, True)

    def test_paid_without_complement(self):
        control = self.control_book(cp=False)
        # Con el complemento ya descargado no hace falta validar.
        self.assertEqual(self.entry(self.build(control=control), U[5]).kind, diot.PPD)
        (self.folder / "2026-11" / f"{U[6]}.xml").unlink()
        sheet = self.build(control=control)
        entry = self.entry(sheet, U[5])
        self.assertEqual((entry.kind, entry.enters, entry.share), (diot.NO_COMPLEMENT, None, Decimal("0.5")))

        store = self.base / "DIOT"
        for item in sheet.pending:
            item.enters = item is entry
        entry.note = "Solicitado el 17/12"
        diot.save_decisions(sheet, store)
        diot.save_declared(sheet, store)

        again = self.build(control=control)
        diot.apply_decisions(again, diot.load_decisions(store, "2026-11"))
        self.assertEqual(again.pending, [])
        self.assertEqual(self.entry(again, U[5]).note, "Solicitado el 17/12")

        # Luego llega el complemento por el mismo pago, pero con fecha en diciembre.
        declared = diot.load_declared(store)
        self.assertIn("Pendiente", self.build(control=control, declared=declared).follow_up[0]["estado"])
        self.write("2026-12", U[6], complement(U[6], "EEE010101EEE", "2026-12-02", U[5], "2320.00", "2000.00", "320.00"))
        december = self.build(month="2026-12", declared=declared)
        late = self.entry(december, U[5])
        self.assertIsNone(late.enters)  # 50% ya declarado + 100%: lo decide el usuario
        self.assertIn("noviembre 2026", late.reason)
        self.assertTrue(december.follow_up[0]["recibido"])

    def test_imss_and_infonavit_do_not_enter(self):
        entries = []
        for uuid, rfc in ((U[1], "IMS421231I45"), (U[2], "INF7205011ZA"), (U[3], "OTR010101AAA")):
            path = self.base / f"{uuid}.xml"
            path.write_text(invoice(uuid, rfc, "2026-11-24"), encoding="utf-8")
            entries.append(diot.read_cfdi(path, RFC))
        cfdis = {cfdi.uuid: cfdi for cfdi in entries}
        for control in (None, {}):  # con y sin control de pagos
            sheet = diot.build(cfdis, RFC, "2026-11", control=control)
            states = {entry.invoice: entry.enters for entry in sheet.entries}
            self.assertEqual((states[U[1]], states[U[2]]), (False, False))
            self.assertIsNot(states[U[3]], False)
        # Guardada sin decidir: sigue la regla. Marcada «Sí» por el usuario: se respeta.
        diot.apply_decisions(sheet, {f"PUE:{U[1]}": {"entra": None, "antecedente": "nota"}, f"PUE:{U[2]}": {"entra": True}})
        states = {entry.invoice: (entry.enters, entry.note) for entry in sheet.entries}
        self.assertEqual((states[U[1]], states[U[2]]), ((False, "nota"), (True, "")))

    def test_not_declared_twice(self):
        store = self.base / "DIOT"
        diot.save_declared(self.build(), store)
        declared = diot.load_declared(store)
        self.assertEqual(self.build(declared=declared).pending, [])  # el mismo mes se puede regenerar
        for items in declared.values():
            for item in items:
                item["mes"] = "2026-10"
        again = self.build(declared=declared)
        self.assertIs(self.entry(again, U[1]).enters, False)
        self.assertIn("Ya se declaró", self.entry(again, U[1]).reason)

    def test_cedula(self):
        path = self.base / "cedula.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "11 Recibidas"
        sheet.append(["Categoría", "¿Entra?", "UUID", "Método", "Total", "IVA 16% factura", "IVA 8% factura", "Importe complemento", "IVA del mes"])
        sheet.append(["PUE del mes pagada en el mes", "Sí", U[1], "PUE", 1160, 160, 0, 0, 160])
        sheet.append(["PUE del mes no pagada en el mes", "No", U[2], "PUE", 580, 80, 0, 0, 80])
        sheet.append(["PPD con complemento de pago", "Sí", U[5], "PPD", 2320, 320, 0, 1160, 160])
        book.save(path)
        result = self.build(cedula=path)
        self.assertEqual((result.source, result.cedula_vat), ("Cédula de impuestos", Decimal("320")))
        self.assertIs(self.entry(result, U[2]).enters, False)
        rows = self.rows(result)
        self.assertEqual((rows["EEE010101EEE", "85"][21], rows["BBB010101BBB", "85"][21]), ("160", "144"))

    def test_excel_and_text(self):
        sheet = self.build()
        rows, _ = diot.diot_rows(sheet.included)
        text = diot.write_text(rows, self.base / "out" / "DIOT.txt")
        lines = text.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), len(rows))
        self.assertTrue(all(line.count("|") == 53 for line in lines))
        book = load_workbook(diot.write_excel(sheet, self.base / "out" / "DIOT.xlsx", rows))
        self.assertEqual(book.sheetnames[:3], ["DIOT 2026-11", "Papel de trabajo", "Resumen"])
        for page in book.worksheets:
            self.assertTrue(any(cell.value for cell in page[2]), page.title)  # sin fila vacía tras los títulos


class PageTests(unittest.TestCase):
    def test_visible_entries(self):
        from types import SimpleNamespace as Item

        from ui.pages.diot import visible_entries

        pue = Item(key="a", kind=diot.PUE, enters=None)
        ppd = Item(key="b", kind=diot.NO_COMPLEMENT, enters=None)
        done = Item(key="c", kind=diot.PUE, enters=True)
        entries = [pue, ppd, done]
        self.assertEqual(visible_entries(entries, "Por validar", "PUE y PPD", set()), [pue, ppd])
        self.assertEqual(visible_entries(entries, "Por validar", "Solo PPD", set()), [ppd])
        # Marcada y sin aplicar: sigue en su lugar.
        self.assertEqual(visible_entries(entries, "Por validar", "Solo PUE", {"c"}), [pue, done])

    def test_months(self):
        from ui.pages.diot import month_options

        self.assertEqual(month_options(date(2027, 1, 5), 3), ["2027-01", "2026-12", "2026-11"])


if __name__ == "__main__":
    unittest.main()

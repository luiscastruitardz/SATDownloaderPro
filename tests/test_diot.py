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

    def build(self, **options):
        cfdis, _ = diot.collect(self.folder, RFC, workers=2)
        return diot.build(cfdis, RFC, date(2026, 11, 1), date(2026, 11, 30), **options)

    def row(self, month, rfc, operation="85"):
        for fields in month.rows:
            if fields[2] == rfc and fields[1] == operation:
                return fields
        self.fail(f"no hay renglón de {rfc} {operation}")

    def test_from_xml(self):
        result = self.build(statuses={U[10]: "0"})
        month = result.months[0]
        self.assertEqual(month.source, "XML")
        bbb = self.row(month, "BBB010101BBB")
        self.assertEqual(len(bbb), 54)
        self.assertEqual((bbb[0], bbb[11], bbb[12], bbb[21], bbb[50], bbb[53]), ("04", "1500", "100", "224", "300", "01"))
        honorarios = self.row(month, "CAHC721020H90", "03")
        self.assertEqual((honorarios[11], honorarios[21], honorarios[47]), ("1000", "160", "107"))
        self.row(month, "DDD010101DDD", "06")
        ppd = self.row(month, "EEE010101EEE")
        self.assertEqual((ppd[11], ppd[21]), ("1000", "160"))
        self.assertFalse(any(fields[2] == "FFF010101FFF" for fields in month.rows))  # cancelada
        self.assertEqual(diot.batch_line(bbb).count("|"), 53)

    def control_book(self):
        path = self.base / "bancos.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "CFDI Microsip"
        sheet.append(["Reporte"])
        sheet.append(["Fecha", "UUID", "Metodo de Pago", "Total MXN", "Estatus SAT", "Fecha Pago", "Fecha CP", "Importe CP"])
        sheet.append([datetime(2026, 11, 5), U[1], "PUE", 1160, "VIGENTE", datetime(2026, 11, 10), None, 0])
        sheet.append([datetime(2026, 11, 6), U[2], "PUE", 580, "VIGENTE", None, None, 0])  # sin pagar
        sheet.append([datetime(2026, 12, 1), U[9], "PUE", 1160, "VIGENTE", datetime(2026, 11, 28), None, 0])  # anticipo
        sheet.append([datetime(2026, 10, 20), U[5], "PPD", 2320, "VIGENTE", datetime(2026, 11, 15), datetime(2026, 11, 15), 1160])
        book.save(path)
        return path

    def test_payment_control(self):
        control = diot.read_payment_control(self.control_book())
        month = self.build(control=control).months[0]
        self.assertEqual(month.source, "Control de pagos")
        bbb = self.row(month, "BBB010101BBB")
        self.assertEqual((bbb[11], bbb[21]), ("1000", "144"))  # 1000 - nota de 16; el anticipo de dic no entra
        ppd = self.row(month, "EEE010101EEE")
        self.assertEqual((ppd[11], ppd[21]), ("1000", "160"))
        self.assertEqual(len(month.entries), 3)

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
        month = self.build(cedula=path).months[0]
        self.assertEqual(month.source, "Cédula de impuestos")
        self.assertEqual(month.cedula_vat, Decimal("320"))
        self.assertEqual(self.row(month, "EEE010101EEE")[21], "160")
        self.assertEqual(self.row(month, "BBB010101BBB")[21], "144")

    def test_excel_and_text(self):
        result = self.build()
        output = self.base / "out" / "DIOT.xlsx"
        texts = diot.write_excel(result, output)
        self.assertEqual([path.name for path in texts], [f"DIOT {RFC} 2026-11.txt"])
        lines = texts[0].read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), len(result.months[0].rows))
        self.assertTrue(all(line.count("|") == 53 for line in lines))
        book = load_workbook(output)
        self.assertEqual(book.sheetnames, ["Resumen", "DIOT 2026-11", "Detalle", "Revisar"])


if __name__ == "__main__":
    unittest.main()

"""Reporte de nóminas (igual a extractor_datos_nomina_xml.py)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

from reports import payroll_excel


def nomina(uuid: str, fecha: str = "2026-05-02T11:01:27", isr: str = "68.47",
           retenido: str = "68.47", depto: str = "MATAMOROS", rfc: str = "CAAE8803021B2") -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:nomina12="http://www.sat.gob.mx/nomina12"
 xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="4.0" Fecha="{fecha}"
 SubTotal="2522.73" Descuento="668.08" Total="1854.65" TipoDeComprobante="N">
  <cfdi:Emisor Rfc="CIG170717P5A" Nombre="COMEDORES"/>
  <cfdi:Receptor Rfc="{rfc}" Nombre="ERASMO CABRAL ADAME"/>
  <cfdi:Complemento>
    <nomina12:Nomina TipoNomina="O" FechaPago="2026-05-02" FechaInicialPago="2026-04-27"
     FechaFinalPago="2026-05-03" TotalPercepciones="2522.73" TotalDeducciones="668.08">
      <nomina12:Receptor Curp="CAAE880302HDGBDR03" NumEmpleado="1622" Departamento="{depto}"/>
      <nomina12:Percepciones>
        <nomina12:Percepcion TipoPercepcion="001" Concepto="Sueldo normal" ImporteGravado="2162.34" ImporteExento="0"/>
        <nomina12:Percepcion TipoPercepcion="001" Concepto="Séptimo día" ImporteGravado="360.39" ImporteExento="0"/>
      </nomina12:Percepciones>
      <nomina12:Deducciones TotalImpuestosRetenidos="{retenido}">
        <nomina12:Deduccion TipoDeduccion="002" Concepto="ISR" Importe="{isr}"/>
        <nomina12:Deduccion TipoDeduccion="001" Concepto="Seguro social" Importe="599.61"/>
      </nomina12:Deducciones>
      <nomina12:OtrosPagos>
        <nomina12:OtroPago TipoOtroPago="002" Concepto="Subsidio" Importe="0">
          <nomina12:SubsidioAlEmpleo SubsidioCausado="12.50"/>
        </nomina12:OtroPago>
      </nomina12:OtrosPagos>
    </nomina12:Nomina>
    <tfd:TimbreFiscalDigital Version="1.1" UUID="{uuid}"/>
  </cfdi:Complemento>
</cfdi:Comprobante>""".encode("utf-8")


class PayrollTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.folder = Path(self._temp.name) / "Emitidos"
        (self.folder / "2026-05").mkdir(parents=True)

    def write(self, name: str, content: bytes):
        (self.folder / "2026-05" / name).write_bytes(content)

    def test_row_like_the_original_script(self):
        self.write("a.xml", nomina("000E3E94-3A34-E047-9A8D-38802CCC968A"))
        result = payroll_excel.collect_payroll(self.folder)
        row = result.rows[0]
        self.assertEqual(result.columns[:15], payroll_excel.MAIN_COLUMNS)
        self.assertEqual(row["Mes"], "may")
        self.assertEqual(row["Ciudad"], "TORREON")
        self.assertEqual(row["ISR XML"], 68.47)
        self.assertEqual(row["PER - Sueldo normal - Total"], 2162.34)
        self.assertEqual(row["DED - Seguro social"], 599.61)
        self.assertEqual(row["OP - Subsidio - SubsidioCausado"], 12.5)
        self.assertEqual(row["Archivo XML"], "a.xml")
        self.assertEqual(result.columns[22:25], ["Total Gravados", "Total Exentos", "Total Perce"])
        self.assertEqual(row["Total Gravados"], 2522.73)
        self.assertEqual(row["Total Exentos"], 0.0)
        self.assertEqual(row["Total Perce"], 2522.73)
        self.assertEqual(result.validations, [])

    def test_cfdi_33_brings_the_employee(self):
        self.write("a.xml", nomina("U1").replace(b"cfd/4", b"cfd/3").replace(b'Version="4.0"', b'Version="3.3"'))
        result = payroll_excel.collect_payroll(self.folder)
        self.assertEqual((result.rows[0]["RFC Receptor"], result.rows[0]["Nombre Receptor"]), ("CAAE8803021B2", "ERASMO CABRAL ADAME"))
        self.assertEqual(result.validations, [])

    def test_concept_repeated_in_one_receipt_is_added(self):
        line = b'<nomina12:Deduccion TipoDeduccion="002" Concepto="ISR" Importe="68.47"/>'
        self.assertIn(line, nomina("U1"))
        self.write("a.xml", nomina("U1", retenido="100.00").replace(line, line + line.replace(b"68.47", b"31.53")))
        result = payroll_excel.collect_payroll(self.folder)
        self.assertEqual((result.rows[0]["ISR XML"], result.rows[0]["DED - ISR"]), (100.0, 100.0))
        self.assertEqual(result.validations, [])

    def test_validations_and_period(self):
        self.write("a.xml", nomina("U1", isr="50", depto="OTRO", rfc="XX"))
        self.write("b.xml", nomina("U1"))
        self.write("c.xml", nomina("U2", fecha="2026-04-30T10:00:00"))
        self.write("d.xml", b'<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" TipoDeComprobante="I"/>')
        result = payroll_excel.collect_payroll(self.folder, date(2026, 5, 1), date(2026, 5, 31))

        self.assertEqual(len(result.rows), 1)  # b es copia de a, c es de abril, d no es nómina
        self.assertEqual(result.copies, ["b.xml"])
        self.assertEqual(result.xml_count, 4)
        self.assertEqual(result.rows[0]["Ciudad"], "NO ENCONTRADO")
        kinds = [item["Tipo Error"] for item in result.validations]
        self.assertEqual(kinds, ["RFC INVALIDO", "ISR INCONSISTENTE"])
        self.assertEqual(result.validations[-1]["Descripcion"], "ISR XML: 50.0 vs Retenido: 68.47")

    def test_duplicate_uuid_is_still_flagged_by_validations(self):
        rows = [{"UUID": "U1", "RFC Receptor": "CAAE8803021B2", "Nombre Receptor": "A", "CURP": "",
                 "SubTotal": 1.0, "Descuento": 0.0, "Total": 1.0, "ISR XML": 0.0,
                 "TotalImpuestosRetenidosDed": 0.0}] * 2
        self.assertEqual(
            [item["Tipo Error"] for item in payroll_excel.validations(rows)],
            ["UUID DUPLICADO", "UUID DUPLICADO"],
        )

    def test_file_named_by_uuid_wins_over_copy(self):
        uuid = "05ADF444-A307-C140-8FC0-F9543C1EFA77"
        self.write("file_0017.xml", nomina(uuid))
        self.write(f"{uuid}.xml", nomina(uuid))
        result = payroll_excel.collect_payroll(self.folder)
        self.assertEqual(result.rows[0]["Archivo XML"], f"{uuid}.xml")
        self.assertEqual(result.copies, ["file_0017.xml"])

    def test_excel_sheets(self):
        self.write("a.xml", nomina("U1", isr="50"))
        result = payroll_excel.collect_payroll(self.folder)
        output = payroll_excel.write_excel(result, Path(self._temp.name) / "Nominas.xlsx")
        book = load_workbook(output)
        self.assertEqual(book.sheetnames, ["Nominas", "Validaciones", "Catalogos"])
        sheet = book["Nominas"]
        self.assertEqual(sheet["A1"].fill.fgColor.rgb, "001F4E78")
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertEqual(book["Validaciones"].max_row, 2)
        self.assertEqual(book["Validaciones"]["A2"].fill.fgColor.rgb, "00FF9999")
        self.assertEqual(book["Catalogos"].max_row, 1 + len(payroll_excel.DEPARTMENTS))
        book.close()


if __name__ == "__main__":
    unittest.main()

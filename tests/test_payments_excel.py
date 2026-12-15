"""Pruebas del Excel de complementos de pago."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from reports.payments_excel import COLUMNS, collect_payments, read_payment_rows, write_excel

UUID_P = "AAAAAAAA-1111-2222-3333-444444444444"
UUID_P10 = "DDDDDDDD-1111-2222-3333-444444444444"
DOC_1 = "BBBBBBBB-1111-2222-3333-444444444444"
DOC_2 = "CCCCCCCC-1111-2222-3333-444444444444"

PAGOS_20 = f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
  xmlns:pago20="http://www.sat.gob.mx/Pagos20"
  xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital"
  Version="4.0" Serie="CP" Folio="15" Fecha="2026-12-08T11:30:00"
  SubTotal="0" Moneda="XXX" Total="0" TipoDeComprobante="P">
  <cfdi:Emisor Rfc="CLA240930JS9" Nombre="CIGSA LAGUNA" RegimenFiscal="601"/>
  <cfdi:Receptor Rfc="EKU9003173C9" Nombre="CLIENTE"/>
  <cfdi:Complemento>
    <pago20:Pagos Version="2.0">
      <pago20:Totales MontoTotalPagos="1740.00"/>
      <pago20:Pago FechaPago="2026-12-05T12:00:00" FormaDePagoP="03"
          MonedaP="MXN" TipoCambioP="1" Monto="1740.00">
        <pago20:DoctoRelacionado IdDocumento="{DOC_1.lower()}" Serie="A" Folio="100"
            MonedaDR="MXN" NumParcialidad="1" ImpSaldoAnt="1160.00"
            ImpPagado="1160.00" ImpSaldoInsoluto="0.00"/>
        <pago20:DoctoRelacionado IdDocumento="{DOC_2}" Serie="A" Folio="101"
            MonedaDR="MXN" NumParcialidad="2" ImpSaldoAnt="1000.00"
            ImpPagado="580.00" ImpSaldoInsoluto="420.00"/>
      </pago20:Pago>
    </pago20:Pagos>
    <tfd:TimbreFiscalDigital Version="1.1" UUID="{UUID_P.lower()}"/>
  </cfdi:Complemento>
</cfdi:Comprobante>""".encode("utf-8")

PAGOS_10 = f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/3"
  xmlns:pago10="http://www.sat.gob.mx/Pagos"
  xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital"
  Version="3.3" Fecha="2021-06-01T09:00:00" Total="0" TipoDeComprobante="P">
  <cfdi:Emisor Rfc="EKU9003173C9" Nombre="PROVEEDOR" RegimenFiscal="601"/>
  <cfdi:Receptor Rfc="CLA240930JS9" Nombre="CIGSA"/>
  <cfdi:Complemento>
    <pago10:Pagos Version="1.0">
      <pago10:Pago FechaPago="2021-05-31T12:00:00" FormaDePagoP="03" MonedaP="USD"
          TipoCambioP="20.1500" Monto="100.00">
        <pago10:DoctoRelacionado IdDocumento="{DOC_1}" MonedaDR="USD"
            MetodoDePagoDR="PPD" NumParcialidad="1" ImpSaldoAnt="100.00"
            ImpPagado="100.00" ImpSaldoInsoluto="0"/>
      </pago10:Pago>
      <pago10:Pago FechaPago="2021-05-31T13:00:00" FormaDePagoP="01" MonedaP="MXN" Monto="50.00"/>
    </pago10:Pagos>
    <tfd:TimbreFiscalDigital UUID="{UUID_P10}"/>
  </cfdi:Complemento>
</cfdi:Comprobante>""".encode("utf-8")

INGRESO = b"""<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
  Fecha="2026-12-08T11:30:00" Total="116.00" TipoDeComprobante="I"/>"""


class ReadPaymentRowsTests(unittest.TestCase):
    def test_pagos_20_one_row_per_invoice(self):
        rows = read_payment_rows(PAGOS_20, "cp.xml")

        self.assertEqual(len(rows), 2)
        first, second = rows
        self.assertEqual(first["UUID"], UUID_P.lower())  # tal como viene en el XML
        self.assertEqual(first["Total"], Decimal("0"))
        self.assertEqual(first["Monto total"], Decimal("1740.00"))
        self.assertEqual(first["Régimen Fiscal Emisor"], "601")
        self.assertEqual(first["Fecha Emisión"], datetime(2026, 12, 8, 11, 30))
        self.assertEqual(first["FechaPago"], date(2026, 12, 5))
        self.assertEqual(first["idDocumento"], DOC_1.lower())  # tal como viene en el XML
        self.assertEqual(first["Serie2"], "A")
        self.assertEqual(first["Folio3"], "100")
        self.assertEqual(second["Parcialidad"], 2)
        self.assertEqual(second["ImpPagado"], Decimal("580.00"))
        self.assertEqual(second["SaldoInsoluto"], Decimal("420.00"))
        self.assertEqual(set(first), set(COLUMNS))

    def test_pagos_10_and_payment_without_invoices(self):
        rows = read_payment_rows(PAGOS_10, "viejo.xml")

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["Tipo Cambio"], Decimal("20.1500"))
        self.assertEqual(rows[0]["Moneda"], "USD")
        # Pagos 1.0 no trae Totales: se suma el monto de los pagos.
        self.assertEqual(rows[0]["Monto total"], Decimal("150.00"))
        self.assertEqual(rows[1]["idDocumento"], "")
        self.assertEqual(rows[1]["ImpPagado"], Decimal("50.00"))
        self.assertEqual(rows[1]["Tipo Cambio"], Decimal("1"))

    def test_other_types_are_ignored(self):
        self.assertIsNone(read_payment_rows(INGRESO, "factura.xml"))

    def test_invalid_xml_raises(self):
        with self.assertRaises(ValueError):
            read_payment_rows(b"<roto", "malo.xml")


class ExcelTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.folder = Path(self._temp.name) / "xml"
        (self.folder / "2026" / "12").mkdir(parents=True)
        (self.folder / "2021").mkdir()
        (self.folder / "2026" / "12" / "cp.xml").write_bytes(PAGOS_20)
        (self.folder / "2021" / "viejo.XML").write_bytes(PAGOS_10)
        (self.folder / "factura.xml").write_bytes(INGRESO)
        (self.folder / "malo.xml").write_bytes(b"<roto")

    def tearDown(self):
        self._temp.cleanup()

    def test_collects_from_subfolders_and_writes_excel(self):
        result = collect_payments(self.folder)

        self.assertEqual(result.xml_count, 4)
        self.assertEqual(result.payment_files, 2)
        self.assertEqual(len(result.rows), 4)
        self.assertEqual(len(result.errors), 1)

        output = write_excel(result, Path(self._temp.name) / "salida" / "pagos.xlsx")
        book = load_workbook(output)
        sheet = book["Complementos de Pago"]

        header = [cell.value for cell in sheet[1]]
        self.assertEqual(header, list(COLUMNS))
        self.assertEqual(sheet.max_row, 5)

        # Ordenado por fecha de emisión: primero el de 2021.
        self.assertEqual(sheet.cell(2, COLUMNS.index("XML") + 1).value, "viejo.XML")

        row = [cell.value for cell in sheet[4]]
        values = dict(zip(COLUMNS, row))
        self.assertEqual(values["Total"], 0)
        self.assertEqual(values["Monto total"], 1740.0)
        self.assertEqual(values["ImpPagado"], 1160.0)
        self.assertIsInstance(values["Fecha Emisión"], datetime)
        self.assertEqual(values["FechaPago"], datetime(2026, 12, 5))
        self.assertEqual(
            sheet.cell(4, COLUMNS.index("FechaPago") + 1).number_format, "dd/mm/yyyy"
        )
        self.assertEqual(
            sheet.cell(4, COLUMNS.index("ImpPagado") + 1).number_format, "#,##0.00"
        )

        self.assertEqual(book["Errores"].max_row, 2)

    def test_same_uuid_in_two_folders_counts_once(self):
        copy = self.folder / "copia"
        copy.mkdir()
        (copy / "CP_COPIA.xml").write_bytes(PAGOS_20)

        result = collect_payments(self.folder)

        self.assertEqual(result.payment_files, 2)
        self.assertEqual(result.repeated, 1)
        self.assertEqual(len(result.rows), 4)

    def test_date_filter(self):
        result = collect_payments(self.folder, start=date(2026, 12, 1), end=date(2026, 12, 31))
        self.assertEqual(result.payment_files, 1)
        self.assertEqual(result.skipped_by_date, 1)
        self.assertEqual(len(result.rows), 2)


if __name__ == "__main__":
    unittest.main()

"""Excel de complementos de pago emitidos (estructura de extraer_complementos_pagos)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from reports.issued_payments_excel import (
    COLUMNS,
    collect_issued_payments,
    read_issued_rows,
    write_excel,
)

UUID = "08ecbf79-3acc-4bb7-9f1f-70c85dea7bc1"
DOC_1 = "197642FB-831B-564E-AED0-A84B13E5F605"
DOC_USD = "EB9CBFB9-46B0-594B-B458-78F1AAD6557E"

PAGO_20 = f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
    xmlns:pago20="http://www.sat.gob.mx/Pagos20"
    xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital"
    Version="4.0" Serie="A" Folio="259" Fecha="2026-11-21T10:49:51"
    SubTotal="0" Moneda="XXX" Total="0" TipoDeComprobante="P">
  <cfdi:Emisor Rfc="CLA240930JS9" Nombre="CIGSA LAGUNA" RegimenFiscal="601"/>
  <cfdi:Receptor Rfc="BBA830831LJ2" Nombre="BBVA MEXICO"/>
  <cfdi:Complemento>
    <pago20:Pagos Version="2.0">
      <pago20:Totales MontoTotalPagos="1276.00"/>
      <pago20:Pago FechaPago="2026-11-18T00:00:00" FormaDePagoP="03" MonedaP="MXN"
          TipoCambioP="1" Monto="1276.00">
        <pago20:DoctoRelacionado IdDocumento="{DOC_1}" Serie="CL" Folio="638"
            MonedaDR="MXN" EquivalenciaDR="1" NumParcialidad="1" ImpSaldoAnt="1160.00"
            ImpPagado="1160.00" ImpSaldoInsoluto="0.00" ObjetoImpDR="02">
          <pago20:ImpuestosDR>
            <pago20:RetencionesDR>
              <pago20:RetencionDR BaseDR="1000.00" ImpuestoDR="001" TipoFactorDR="Tasa"
                  TasaOCuotaDR="0.012500" ImporteDR="12.50"/>
            </pago20:RetencionesDR>
            <pago20:TrasladosDR>
              <pago20:TrasladoDR BaseDR="1000.00" ImpuestoDR="002" TipoFactorDR="Tasa"
                  TasaOCuotaDR="0.160000" ImporteDR="160.00"/>
            </pago20:TrasladosDR>
          </pago20:ImpuestosDR>
        </pago20:DoctoRelacionado>
        <pago20:DoctoRelacionado IdDocumento="{DOC_USD}" Serie="CL" Folio="639"
            MonedaDR="USD" EquivalenciaDR="0.05" NumParcialidad="2" ImpSaldoAnt="10.00"
            ImpPagado="5.80" ImpSaldoInsoluto="4.20" ObjetoImpDR="02">
          <pago20:ImpuestosDR>
            <pago20:TrasladosDR>
              <pago20:TrasladoDR BaseDR="5.00" ImpuestoDR="002" TipoFactorDR="Tasa"
                  TasaOCuotaDR="0.080000" ImporteDR="0.40"/>
              <pago20:TrasladoDR BaseDR="2.00" ImpuestoDR="002" TipoFactorDR="Exento"/>
            </pago20:TrasladosDR>
          </pago20:ImpuestosDR>
        </pago20:DoctoRelacionado>
      </pago20:Pago>
      <pago20:Pago FechaPago="2026-11-20T12:00:00" FormaDePagoP="03" MonedaP="MXN" Monto="50.00"/>
    </pago20:Pagos>
    <tfd:TimbreFiscalDigital Version="1.1" UUID="{UUID}"/>
  </cfdi:Complemento>
</cfdi:Comprobante>""".encode("utf-8")

FACTURA = b"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0"
    Fecha="2026-11-02T10:00:00" Total="116" TipoDeComprobante="I"/>"""


class ReadIssuedRowsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = read_issued_rows(PAGO_20, "cp.xml")

    def test_one_row_per_invoice_and_one_for_payment_without_invoices(self):
        self.assertEqual(len(self.rows), 3)
        self.assertEqual([row["Número de pago"] for row in self.rows], [1, 1, 2])
        self.assertEqual(self.rows[2]["ID Documento"], "")
        self.assertEqual(self.rows[2]["Imp Pagado"], Decimal("0"))
        self.assertEqual(self.rows[2]["Monto del Pago"], Decimal("50.00"))

    def test_values_are_kept_as_in_the_xml(self):
        first = self.rows[0]
        self.assertEqual(first["UUID Complemento"], UUID)
        self.assertEqual(first["ID Documento"], DOC_1)
        self.assertEqual(first["Serie complemento"], "A")
        self.assertEqual(first["Folio Factura"], "638")
        self.assertEqual(first["Objeto Impuesto"], "02")
        self.assertEqual(first["Equivalencia DR"], "1")
        self.assertEqual(first["Fecha emisión complemento"], datetime(2026, 11, 21, 10, 49, 51))
        self.assertEqual(first["Fecha Pago"], date(2026, 11, 18))

    def test_taxes_by_rate(self):
        first = self.rows[0]
        self.assertEqual(first["Base IVA 16%"], Decimal("1000.00"))
        self.assertEqual(first["IVA 16%"], Decimal("160.00"))
        self.assertEqual(first["ISR Retenido"], Decimal("12.50"))
        self.assertEqual(first["IVA Retenido"], Decimal("0.00"))

    def test_taxes_are_converted_to_payment_currency(self):
        second = self.rows[1]
        self.assertEqual(second["Base IVA 8%"], Decimal("100.00"))
        self.assertEqual(second["IVA 8%"], Decimal("8.00"))
        self.assertEqual(second["Base IVA Exento"], Decimal("40.00"))

    def test_other_types_are_ignored(self):
        self.assertIsNone(read_issued_rows(FACTURA, "f.xml"))


class CollectIssuedPaymentsTests(unittest.TestCase):
    def test_excel_has_exact_columns_and_repeated_xml_counts_once(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "xml"
            (folder / "2026-11").mkdir(parents=True)
            (folder / "2026-11" / f"{UUID}.xml").write_bytes(PAGO_20)
            (folder / "copia.xml").write_bytes(PAGO_20)
            (folder / "factura.xml").write_bytes(FACTURA)
            (folder / "roto.xml").write_bytes(b"8|UUID|9")

            result = collect_issued_payments(folder, date(2026, 11, 1), date(2026, 11, 30))
            output = write_excel(result, Path(temp) / "salida.xlsx")

            book = load_workbook(output)
            sheet = book["Complementos de Pago"]
            header = [cell.value for cell in sheet[1]]
            pago = sheet.cell(row=2, column=COLUMNS.index("Fecha Pago") + 1)
            errors = book["Errores"].max_row - 1
            book.close()

        self.assertEqual(result.payment_files, 1)
        self.assertEqual(result.repeated, 1)
        self.assertEqual(len(result.rows), 3)
        self.assertEqual(header, list(COLUMNS))
        self.assertEqual(len(header), 33)
        self.assertEqual(pago.number_format, "dd/mm/yyyy")
        self.assertEqual(errors, 1)

    def test_period_filters_by_complement_issue_date(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "cp.xml").write_bytes(PAGO_20)
            result = collect_issued_payments(folder, date(2026, 12, 1), date(2026, 12, 31))

        self.assertEqual(result.rows, [])
        self.assertEqual(result.skipped_by_date, 1)


if __name__ == "__main__":
    unittest.main()

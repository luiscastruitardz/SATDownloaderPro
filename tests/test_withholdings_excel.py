"""Pruebas del reporte de retenciones (PUE por emisión, PPD por pago, en pesos)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from reports.withholdings_excel import (
    ISSUED,
    RECEIVED,
    collect_withholdings,
    write_excel,
)

RFC = "CLA240930JS9"
PROVIDER = "EKU9003173C9"
CLIENT = "XAXX010101000"


def invoice(uuid, issuer, receiver, fecha, method, withheld, *, currency="MXN",
            rate="", subtotal="1000.00", total="1120.00", kind="I", vat="160.00"):
    retenciones = "".join(
        f'<cfdi:Retencion Impuesto="{tax}" Importe="{amount}"/>'
        for tax, amount in withheld
    )
    retenciones = f"<cfdi:Retenciones>{retenciones}</cfdi:Retenciones>" if withheld else ""
    rate_attr = f' TipoCambio="{rate}"' if rate else ""
    return f"""<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
  xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="4.0"
  Fecha="{fecha}" TipoDeComprobante="{kind}" MetodoPago="{method}" FormaPago="99"
  Moneda="{currency}"{rate_attr} SubTotal="{subtotal}" Total="{total}" Serie="A" Folio="1">
  <cfdi:Emisor Rfc="{issuer}" Nombre="EMISOR"/>
  <cfdi:Receptor Rfc="{receiver}" Nombre="RECEPTOR"/>
  <cfdi:Impuestos>{retenciones}
    <cfdi:Traslados><cfdi:Traslado Impuesto="002" Importe="{vat}"/></cfdi:Traslados>
  </cfdi:Impuestos>
  <cfdi:Complemento><tfd:TimbreFiscalDigital UUID="{uuid}"/></cfdi:Complemento>
</cfdi:Comprobante>""".encode("utf-8")


def payment(uuid, issuer, receiver, fecha_pago, documents):
    docs = ""
    for doc_uuid, currency, equivalence, paid, withheld in documents:
        retenciones = "".join(
            f'<pago20:RetencionDR ImpuestoDR="{tax}" ImporteDR="{amount}"/>'
            for tax, amount in withheld
        )
        impuestos = (
            f"<pago20:ImpuestosDR><pago20:RetencionesDR>{retenciones}"
            "</pago20:RetencionesDR></pago20:ImpuestosDR>"
            if withheld else ""
        )
        docs += (
            f'<pago20:DoctoRelacionado IdDocumento="{doc_uuid}" MonedaDR="{currency}" '
            f'EquivalenciaDR="{equivalence}" NumParcialidad="1" ImpPagado="{paid}">'
            f"{impuestos}</pago20:DoctoRelacionado>"
        )
    return f"""<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
  xmlns:pago20="http://www.sat.gob.mx/Pagos20"
  xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="4.0"
  Fecha="{fecha_pago}" TipoDeComprobante="P" Total="0" Moneda="XXX">
  <cfdi:Emisor Rfc="{issuer}" Nombre="EMISOR"/>
  <cfdi:Receptor Rfc="{receiver}" Nombre="RECEPTOR"/>
  <cfdi:Complemento>
    <pago20:Pagos Version="2.0">
      <pago20:Pago FechaPago="{fecha_pago}" MonedaP="MXN" TipoCambioP="1" Monto="1">{docs}</pago20:Pago>
    </pago20:Pagos>
    <tfd:TimbreFiscalDigital UUID="{uuid}"/>
  </cfdi:Complemento>
</cfdi:Comprobante>""".encode("utf-8")


U = [f"{n:08d}-0000-0000-0000-000000000000" for n in range(10)]


class WithholdingsTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.folder = Path(self._temp.name) / "xml"
        self.folder.mkdir()
        files = {
            # Recibida PUE (flete): retuve IVA 4%.
            "flete.xml": invoice(U[1], PROVIDER, RFC, "2026-11-10T10:00:00", "PUE",
                                 [("002", "40.00")]),
            # Recibida PPD en dólares (honorarios), pagada en noviembre.
            "honorarios.xml": invoice(U[2], PROVIDER, RFC, "2026-10-20T10:00:00", "PPD",
                                      [("001", "10.00"), ("002", "10.67")],
                                      currency="USD", rate="20.0000",
                                      subtotal="100.00", total="95.33", vat="16.00"),
            "pago_honorarios.xml": payment(U[3], PROVIDER, RFC, "2026-11-05T12:00:00",
                                           [(U[2], "USD", "0.05", "95.33",
                                             [("001", "10.00"), ("002", "10.67")])]),
            # Emitida PUE: el cliente me retuvo ISR.
            "emitida.xml": invoice(U[4], RFC, CLIENT, "2026-12-01T09:00:00", "PUE",
                                   [("001", "100.00")]),
            # Emitida PPD sin pago todavía.
            "emitida_ppd.xml": invoice(U[5], RFC, CLIENT, "2026-12-02T09:00:00", "PPD",
                                       [("002", "106.67")]),
            # Sin retenciones y de otra empresa: no aparecen.
            "normal.xml": invoice(U[6], PROVIDER, RFC, "2026-11-11T10:00:00", "PUE", []),
            "ajena.xml": invoice(U[7], PROVIDER, CLIENT, "2026-11-11T10:00:00", "PUE",
                                 [("002", "40.00")]),
            "roto.xml": b"<cfdi:Comprobante",
        }
        for name, content in files.items():
            (self.folder / name).write_bytes(content)

    def tearDown(self):
        self._temp.cleanup()

    def test_invoices_are_split_by_side(self):
        result = collect_withholdings(self.folder, RFC)

        received = {r.uuid: r for r in result.invoices if r.side == RECEIVED}
        issued = {r.uuid: r for r in result.invoices if r.side == ISSUED}

        self.assertEqual(set(received), {U[1], U[2]})
        self.assertEqual(set(issued), {U[4], U[5]})
        self.assertEqual(received[U[1]].method, "PUE")
        self.assertEqual(received[U[1]].transferred_vat, Decimal("160.00"))
        self.assertEqual(received[U[2]].withheld_mxn("ISR"), Decimal("200.0000"))
        self.assertEqual(len(result.errors), 1)

    def test_ppd_status(self):
        result = collect_withholdings(self.folder, RFC)
        status = {r.uuid: r.ppd_status for r in result.invoices}

        self.assertEqual(status[U[1]], "")
        self.assertEqual(status[U[2]], "Pagada")
        self.assertEqual(status[U[5]], "Sin complemento de pago")

    def test_payment_withholding_converted_to_pesos(self):
        result = collect_withholdings(self.folder, RFC)

        self.assertEqual(len(result.payments), 1)
        paid = result.payments[0]
        self.assertEqual(paid.side, RECEIVED)
        self.assertEqual(paid.paid_at, date(2026, 11, 5))
        # 10 USD retenidos / 0.05 = 200 pesos.
        self.assertEqual(paid.withheld_mxn("ISR"), Decimal("200"))
        self.assertEqual(paid.source, "Complemento")

    def test_monthly_summary_pue_by_issue_ppd_by_payment(self):
        monthly = collect_withholdings(self.folder, RFC).monthly()

        november = monthly[RECEIVED]["2026-11"]
        self.assertEqual(november["IVA PUE"], Decimal("40.00"))
        self.assertEqual(november["ISR PPD"], Decimal("200"))
        self.assertEqual(november["IVA PPD"], Decimal("213.4"))
        # La PPD de octubre no cuenta en octubre: se pagó en noviembre.
        self.assertNotIn("2026-10", monthly[RECEIVED])

        self.assertEqual(monthly[ISSUED]["2026-12"]["ISR PUE"], Decimal("100.00"))
        self.assertEqual(monthly[ISSUED]["2026-12"]["IVA PPD"], Decimal("0"))

    def test_period_filters_by_withholding_date(self):
        result = collect_withholdings(
            self.folder, RFC, start=date(2026, 11, 1), end=date(2026, 11, 30)
        )
        self.assertEqual({r.uuid for r in result.invoices}, {U[1]})
        self.assertEqual(len(result.payments), 1)

    def test_excel_sheets(self):
        result = collect_withholdings(self.folder, RFC)
        output = write_excel(result, Path(self._temp.name) / "ret.xlsx")
        book = load_workbook(output)

        self.assertEqual(
            book.sheetnames,
            ["Resumen", "Facturas Recibidos", "Pagos PPD Recibidos",
             "Facturas Emitidos", "Pagos PPD Emitidos", "Errores"],
        )
        received = book["Facturas Recibidos"]
        header = [c.value for c in received[1]]
        self.assertEqual(received.max_row, 3)
        self.assertIn("Método de Pago", header)
        first = dict(zip(header, [c.value for c in received[2]]))
        self.assertEqual(first["UUID"], U[2])
        self.assertEqual(first["Mes de la Retención"], "Según pago")
        self.assertEqual(first["ISR Retenido MXN"], 200.0)

        resumen = [[c.value for c in row] for row in book["Resumen"].iter_rows()]
        self.assertIn(["2026-11", 40.0, 213.4, 253.4, 0.0, 200.0, 200.0, 0.0, 0.0, 0.0],
                      resumen)


if __name__ == "__main__":
    unittest.main()

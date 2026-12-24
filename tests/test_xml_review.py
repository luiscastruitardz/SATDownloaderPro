"""Validación de los XML descargados."""

from __future__ import annotations

import base64
import os
import re
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from lxml import etree
from openpyxl import Workbook, load_workbook

from reports import diot, efos_69b, xml_review, xml_rules
from reports.duplicates import Transfer
from tests.test_diot import RFC, complement
from tests.test_diot import invoice as plain_invoice

U = [f"00000000-0000-0000-0000-{index:012d}" for index in range(60)]
COMPANY, PERSON = "BBB010101BBB", "CAHC721020H90"
TODAY = date(2026, 12, 24)


def invoice(uuid, issuer=COMPANY, day="2026-11-05", form=None, use="G03", regime=None, text="Producto", change=(), **options):
    """La factura de prueba de la DIOT con los datos que exige el CFDI 4.0."""

    method = options.get("method", "PUE")
    regime = regime or ("612" if len(issuer) == 13 else "601")
    xml = plain_invoice(uuid, issuer, day, regime=regime, **options)
    form = form or ("99" if method == "PPD" else "03")
    vat, isr, ret = options.get("vat", "160.00"), options.get("isr") or "0", options.get("ret_vat") or "0"
    for old, new in (
        ('TipoDeComprobante=', f'FormaPago="{form}" TipoDeComprobante='),
        ('Nombre="EMPRESA"/>', f'Nombre="EMPRESA" DomicilioFiscalReceptor="27000" RegimenFiscalReceptor="601" UsoCFDI="{use}"/>'),
        ('<cfdi:Concepto ', f'<cfdi:Concepto Descripcion="{text}" '),
        ('<cfdi:Impuestos>' if not (options.get("isr") or options.get("ret_vat")) else '<cfdi:Impuestos><cfdi:Retenciones>',
         f'<cfdi:Impuestos TotalImpuestosTrasladados="{vat}" TotalImpuestosRetenidos="{D(isr) + D(ret)}">'
         + ('<cfdi:Retenciones>' if options.get("isr") or options.get("ret_vat") else "")),
        *change,
    ):
        at = xml.rfind(old) if old.startswith("<cfdi:Impuestos>") else xml.find(old)
        assert at >= 0, old
        xml = xml[:at] + new + xml[at + len(old):]
    return xml


def payment(uuid, document, issuer=COMPANY, issued="2026-11-20", paid="2026-11-15", amount="1160.00", form="03"):
    xml = complement(uuid, issuer, paid, document, amount, "1000.00", "160.00")
    xml = xml.replace(f'Fecha="{paid}T12', f'Fecha="{issued}T12', 1).replace("<pago20:Pago ", f'<pago20:Pago FormaDePagoP="{form}" ')
    xml = xml.replace(" <cfdi:Complemento>", ' <cfdi:Conceptos><cfdi:Concepto ClaveProdServ="84111506" Descripcion="Pago" Importe="0"/></cfdi:Conceptos><cfdi:Complemento>', 1)
    return xml.replace('Nombre="EMPRESA"/>', 'Nombre="EMPRESA" DomicilioFiscalReceptor="27000" RegimenFiscalReceptor="601" UsoCFDI="CP01"/>')


class Folder(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        self.cache = xml_review.Cache(self.base / "data" / "validacion.db")
        self.notes = self.base / "notas"
        for index in range(50, 54):  # facturas correctas: fijan los datos de la empresa
            self.write(U[index], invoice(U[index], subtotal=f"{index}.00", vat=f"{index * 16 / 100:.2f}"))

    def write(self, uuid, content, month="2026-11", side="Recibidos"):
        path = self.base / side / RFC / month / f"{uuid}.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return path

    def metadata(self, rows, side="Recibidos"):
        head = "Uuid~RfcEmisor~NombreEmisor~RfcReceptor~NombreReceptor~PacCertifico~FechaEmision~FechaCertificacionSat~Monto~EfectoComprobante~Estatus~FechaCancelacion"
        lines = [f"{uuid}~{COMPANY}~P~{RFC}~E~X~2026-11-05 10:00:00~2026-11-05 10:00:00~1~I~{'0' if when else '1'}~{when}" for uuid, when in rows]
        path = self.base / f"{side}Metadata" / RFC / "2026-11" / "m.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\r\n".join([head, *lines]), encoding="utf-8")

    def book(self, paid, movements=()):
        """Control de pagos (folio fiscal, fecha y, si no es 1,160, importe) y auxiliar de bancos (folio, fecha e importe)."""

        path = self.base / "bancos.xlsx"
        book = Workbook()
        book.active.title = "CFDI Microsip"
        book.active.append(["Fecha", "UUID", "Metodo de Pago", "Total MXN", "Estatus SAT", "Fecha Pago", "Pagado", "Fecha CP", "Importe CP"])
        for uuid, day, *money in paid:
            book.active.append([datetime(2026, 11, 5), uuid, "", 1160, "VIGENTE", day, *(money or [1160]), None, 0])
        if movements:
            sheet = book.create_sheet("Aux Bancos")
            sheet.append(["Auxiliar de bancos"])
            sheet.append(["Fecha", "Póliza", "Referencia", "Descripción", "Debe", "Haber"])
            for folio, day, money in movements:
                sheet.append([day, "E 1", folio, "PAGO", None, money])
        book.save(path)
        return path

    def load(self, side="Recibidos", year=2026, today=TODAY, **options):
        return xml_review.load(self.base, RFC, side, year, self.cache, xml_review.Accepted(self.notes), today=today, **options)

    def keys(self, review=None, **options):
        review = review or self.load(**options)
        return {row.xml.uuid: [issue.key for issue in row.issues] for row in review.rows if row.issues}


class RuleTests(Folder):
    def test_right_invoices_are_ok(self):
        self.write(U[1], invoice(U[1], PERSON, isr="100.00", ret_vat="106.67"))
        self.write(U[2], invoice(U[2], method="PPD"))
        self.write(U[3], payment(U[3], U[2]))
        review = self.load(bank_files=[self.book([(U[2], datetime(2026, 11, 15))])])
        self.assertEqual({row.state for row in review.rows}, {xml_review.OK})
        self.assertEqual(xml_review.summary(review.rows), "7 OK, 0 por revisar y 0 por corregir")

    def test_receiver_and_issuer(self):
        self.write(U[1], invoice(U[1], change=((f'Rfc="{RFC}"', 'Rfc="ZZZ010101ZZZ"'),)))
        self.write(U[2], invoice(U[2], RFC, change=((f'Receptor Rfc="{RFC}"', 'Receptor Rfc="ZZZ010101ZZZ"'),)))
        self.write(U[3], invoice(U[3], change=(('Nombre="EMPRESA"', 'Nombre="OTRA"'), ('"27000"', '"64000"'), ('RegimenFiscalReceptor="601"', 'RegimenFiscalReceptor="603"'))))
        self.write(U[4], invoice(U[4], use="S01", subtotal="11.00", vat="1.76"))
        self.write(U[5], invoice(U[5], use="G02", subtotal="12.00", vat="1.92"))
        self.write(U[6], invoice(U[6], regime="612", subtotal="13.00", vat="2.08"))  # persona moral con régimen de física
        self.write(U[7], invoice(U[7], change=(('DomicilioFiscalReceptor="27000" ', ""),), subtotal="14.00", vat="2.24"))
        self.assertEqual(self.keys(), {
            U[1]: ["receiver"], U[2]: ["own"], U[3]: ["receiver_name", "receiver_zip", "receiver_regime"], U[4]: ["use_none"],
            U[5]: ["use_returns"], U[6]: ["issuer_regime"], U[7]: ["missing_data"]})

    def test_payment(self):
        fuel = {"key": "15101514", "day": "2026-06-05"}
        self.write(U[1], invoice(U[1], form="01", subtotal="1700.00", vat="272.00"))  # 1,972: sí se puede en efectivo
        self.write(U[2], invoice(U[2], form="01", subtotal="1800.00", vat="288.00"))
        self.write(U[3], invoice(U[3], form="01", **fuel), "2026-06")  # combustible: ni un peso, y sin complemento
        self.write(U[4], invoice(U[4], form="99", subtotal="21.00", vat="3.36"))
        self.write(U[5], invoice(U[5], method="PPD", form="03", subtotal="22.00", vat="3.52"))
        self.write(U[6], invoice(U[6], method="PPD", subtotal="23.00", vat="3.68"))
        self.write(U[7], invoice(U[7], method="PPD", subtotal="1000.00"))
        self.write(U[8], payment(U[8], U[7]))
        self.write(U[9], payment(U[9], U[7], issued="2026-12-06", amount="1500.00", form="01"), "2026-12")
        self.write(U[10], payment(U[10], U[1], form="99"))
        self.write(U[11], invoice(U[11], subtotal="24.00", vat="3.84"))
        self.write(U[12], invoice(U[12], day="2026-01-05", subtotal="25.00", vat="4.00"), "2026-01")
        paid = [(U[6], datetime(2026, 11, 15)), (U[11], datetime(2026, 12, 2)), (U[12], datetime(2025, 12, 30))]
        options = {"bank_files": [self.book(paid)]}
        self.assertEqual(self.keys(**options), {
            U[2]: ["cash"], U[3]: ["fuel_cash", "fuel_permit"], U[4]: ["pue_99"], U[5]: ["ppd_form"], U[6]: ["no_complement"],
            U[7]: ["overpaid"], U[9]: ["late_complement"], U[10]: ["complement_99", "pue_complement"], U[11]: ["pue_later"], U[12]: ["other_year"]})
        early = self.keys(today=date(2026, 12, 5), **options)
        self.assertNotIn(U[6], early)  # el proveedor tiene hasta el día 5 del mes siguiente

    def test_complement_against_the_books(self):
        def ppd(index, folio, **options):
            self.write(U[index], invoice(U[index], method="PPD", change=((' Fecha="', f' Folio="{folio}" Fecha="'),), **options))

        for index, folio in ((1, 101), (2, 102), (3, 103), (4, 104), (5, 105), (6, 106), (7, 107)):
            ppd(index, folio, subtotal="1000.00")
        self.write(U[11], payment(U[11], U[1]))  # igual
        self.write(U[12], payment(U[12], U[2], paid="2026-11-13"))  # mismo mes
        self.write(U[13], payment(U[13], U[3], issued="2026-11-04", paid="2026-10-30"))  # otro mes
        self.write(U[14], payment(U[14], U[4], amount="900.00"))  # otro importe
        self.write(U[15], payment(U[15], U[5], amount="600.00", paid="2026-11-10"))  # dos pagos: el control solo trae el primero
        self.write(U[16], payment(U[16], U[5], amount="560.00", paid="2026-11-18"))
        self.write(U[17], payment(U[17], U[6]))  # contabilidad no lo tiene
        self.write(U[18], payment(U[18], U[7], amount="600.00", paid="2026-11-10"))  # falta el complemento del segundo pago
        paid = [(U[index], datetime(2026, 11, 15)) for index in (1, 2, 3, 4)]
        paid += [(U[5], datetime(2026, 11, 10)), (U[6], None, 0), (U[7], datetime(2026, 11, 10)), (U[50], datetime(2026, 11, 1)), (U[51], datetime(2026, 11, 30))]
        movements = [(folio, datetime(2026, 11, day), money) for folio in (105, "107") for day, money in ((10, 600), (18, 560))]
        review = self.load(bank_files=[self.book(paid, movements)])
        self.assertEqual({uuid: keys for uuid, keys in self.keys(review).items() if uuid not in (U[50], U[51])}, {
            U[12]: ["pay_date"], U[13]: ["pay_month"], U[14]: ["pay_amount"], U[17]: ["pay_missing"], U[7]: ["no_complement"]})
        rows = {row.xml.uuid: row for row in review.rows}
        self.assertEqual(rows[U[11]].compared, ["Factura 101: complemento 15/11/2026 por 1,160.00; contabilidad 15/11/2026 por 1,160.00."])
        self.assertEqual(rows[U[12]].wrong, "Fecha de pago distinta a contabilidad: el complemento dice 13/11/2026 y contabilidad 15/11/2026, 2 días después")
        self.assertEqual(rows[U[14]].wrong, "Importe distinto al pagado en contabilidad: factura 104, complemento por 900.00 y contabilidad por 1,160.00, diferencia de 260.00")
        self.assertEqual(rows[U[7]].wrong, "PPD pagada sin complemento de pago: falta el del pago del 18/11/2026 por 560.00")
        self.assertEqual(len(rows[U[5]].compared), 2)

    def test_late_complement_of_the_same_month_is_fine(self):
        for index, folio in ((1, 101), (2, 102), (3, 103)):
            self.write(U[index], invoice(U[index], method="PPD", change=((' Fecha="', f' Folio="{folio}" Fecha="'),)))
        self.write(U[11], payment(U[11], U[1], issued="2026-12-14", paid="2026-11-16"))  # después del límite y otro día del mismo mes
        self.write(U[12], payment(U[12], U[2], paid="2026-11-13"))  # solo otro día del mismo mes
        self.write(U[13], payment(U[13], U[3], issued="2026-12-14", paid="2026-11-30"))  # después del límite y otro mes
        control = [(U[1], datetime(2026, 11, 17)), (U[2], datetime(2026, 11, 15)), (U[3], datetime(2026, 12, 1))]
        review = self.load(bank_files=[self.book(control)])
        rows = {row.xml.uuid: row for row in review.rows}
        self.assertEqual([(rows[U[index]].state, rows[U[index]].incidences, rows[U[index]].alert) for index in (11, 12, 13)], [
            ("OK con observaciones", "Actualizar visor", True), ("OK con observaciones", "Fecha distinta, mismo mes", False),
            ("Corregir", "Fecha de pago distinta · Actualizar visor", True)])
        self.assertIn("Fecha de pago distinta a contabilidad: el complemento dice 16/11/2026", rows[U[11]].wrong)  # sigue en el detalle
        self.assertEqual(xml_review.visor_notice(review.rows), "Actualizar visor de noviembre de 2026: 2 complementos emitidos después.")
        self.assertEqual(xml_review.summary(review.rows), "9 OK (2 con observaciones), 0 por revisar y 1 por corregir")  # con las 4 facturas base
        accepted = xml_review.Accepted(self.base / "aceptadas")
        accepted.accept(rows[U[11]], "Ya bajé el visor")
        accepted.split(rows[U[11]])
        self.assertEqual((rows[U[11]].state, rows[U[11]].alert), ("OK (aceptada)", False))

    def test_policy(self):
        self.write(U[1], invoice(U[1], method="PPD"))
        self.write(U[2], payment(U[2], U[1]))
        self.write(U[3], invoice(U[3]))
        self.write(U[4], invoice(U[4], subtotal="12.00", vat="1.92"))
        self.write(U[5], invoice(U[5], subtotal="13.00", vat="2.08"))
        self.metadata([(U[5], "2026-11-09 08:00:00")])
        path = self.base / "bancos.xlsx"
        book = Workbook()
        book.active.append(["UUID", "Fecha Reg", "Poliza Reg", "Fecha Pago", "Poliza Pago", "Pagado", "Fecha CP"])
        book.active.append([U[1], datetime(2026, 11, 6), "C 774", datetime(2026, 11, 15), "E 409", 1160, None])
        book.active.append([U[3], None, "SIN R", None, "SIN P", 0, None])
        book.save(path)
        rows = {row.xml.uuid: row for row in self.load(bank_files=[path]).rows}
        self.assertEqual([rows[U[index]].policy for index in range(1, 6)],
                         ["C 774 (nov) · pago E 409 (nov)", "pago E 409 (nov)", "Sin póliza", "Sin póliza", ""])
        self.assertEqual((rows[U[3]].state, self.load().rows[0].policy), ("OK", ""))  # no cambia el estatus; sin Bancos no se sabe

    def test_every_rule_has_one_incidence(self):
        listed = [key for keys in xml_rules.CATALOG.values() for key in keys]
        self.assertEqual(sorted(listed), sorted(xml_rules.RULES))

    def test_two_complements_for_the_same_payment(self):
        def named(index, folio, issued):
            self.write(U[index], payment(U[index], U[1], issued=issued).replace(' Fecha="', f' Serie="P" Folio="{folio}" Fecha="', 1))

        self.write(U[1], invoice(U[1], method="PPD", change=((' Fecha="', ' Serie="F" Folio="2188" Fecha="'),)))
        named(3, 215, "2026-11-18")
        named(2, 211, "2026-11-15")
        rows = {row.xml.uuid: row for row in self.load(bank_files=[self.book([(U[1], datetime(2026, 11, 15))])]).rows}
        self.assertEqual(rows[U[1]].wrong, "Complemento de pago repetido: P211 del 15/11/2026 y P215 del 18/11/2026 traen el mismo pago "
                                           "del 15/11/2026 por 1,160.00. Ninguno aparece cancelado")
        self.assertEqual(rows[U[1]].compared, ["Factura F2188: complementos P211 y P215, 15/11/2026 por 2,320.00 en total; contabilidad 15/11/2026 por 1,160.00."])
        self.assertEqual(rows[U[2]].wrong, "Complemento de pago repetido: la factura F2188 también está pagada en P215 del 18/11/2026, que tampoco aparece cancelado")

    def test_folio_of_another_supplier(self):
        self.write(U[1], invoice(U[1], method="PPD"))
        self.write(U[2], payment(U[2], U[1]))
        review = self.load(bank_files=[self.book([(U[1], datetime(2026, 11, 15), 3000)])])
        self.assertEqual(self.keys(review), {U[1]: ["pay_twice"]})  # el complemento no se señala

    def test_taxes(self):
        self.write(U[1], invoice(U[1], change=(('Total="1160.00"', 'Total="1170.00"'),)))
        self.write(U[2], invoice(U[2], vat="100.00", subtotal="900.00"))
        self.write(U[3], invoice(U[3], vat="80.00", rate="0.080000"))
        self.write(U[4], invoice(U[4], vat="110.00", rate="0.110000"))
        self.write(U[5], invoice(U[5], kind="E", use="G02", subtotal="31.00", vat="4.96"))
        self.assertEqual(self.keys(), {U[1]: ["total"], U[2]: ["vat_math"], U[3]: ["vat_border"], U[4]: ["vat_rate"], U[5]: ["credit_alone"]})

    def test_withholdings(self):
        other = "CAHC721020H91"
        self.write(U[1], invoice(U[1], PERSON, key="80121600"))
        self.write(U[2], invoice(U[2], PERSON, key="50101500"))  # vende productos: no se retiene
        self.write(U[3], invoice(U[3], PERSON, regime="606"))
        self.write(U[4], invoice(U[4], PERSON, isr="50.00", ret_vat="106.67"))
        self.write(U[5], invoice(U[5], PERSON, isr="100.00", ret_vat="40.00"))
        self.write(U[6], invoice(U[6], other, regime="626"))
        self.write(U[7], invoice(U[7], other, regime="626", isr="100.00", ret_vat="106.67"))
        self.write(U[8], invoice(U[8], other, regime="626", isr="12.50", key="82121500"))
        self.write(U[9], invoice(U[9], key="78101800", text="Flete Torreón a Saltillo"))
        self.write(U[10], invoice(U[10], text="Compra de desperdicio de cartón"))
        self.write(U[11], invoice(U[11], key="76121500", text="Recolección de desperdicio"))  # es un servicio
        self.write(U[12], invoice(U[12], PERSON, text="Comisión por ventas"))
        review = self.load()
        self.assertEqual(self.keys(review), {
            U[1]: ["fees"], U[3]: ["rent"], U[4]: ["isr_rate"], U[5]: ["vat_two_thirds"], U[6]: ["resico"], U[7]: ["resico_rate"],
            U[8]: ["vat_services"], U[9]: ["freight"], U[10]: ["scrap"], U[12]: ["commission"]})
        texts = {row.xml.uuid: row.wrong for row in review.rows}
        self.assertEqual(texts[U[6]], "RESICO sin ISR del 1.25%: el proveedor es régimen 626 y no trae la retención; debía ser 12.50, el 1.25% de 1,000.00")
        self.assertEqual(texts[U[9]], "Transporte de bienes sin IVA del 4%: concepto «Flete Torreón a Saltillo», clave 78101800; no trae la retención, serían 40.00")
        self.assertEqual({row.state for row in review.rows if row.xml.uuid in (U[3], U[6])}, {xml_review.FIX})

    def test_efos_and_duplicates(self):
        listed = efos_69b.SatList("69-B", rows={
            COMPANY: efos_69b.Listed(COMPANY, "X", "Presunto", "69-B"), PERSON: efos_69b.Listed(PERSON, "X", "Sentencia Favorable", "69-B")})
        paths = [self.write(U[1], invoice(U[1])), self.write(U[2], invoice(U[2], PERSON))]
        xmls = [xml_rules.read(path, RFC) for path in paths]
        found = xml_rules.check(xmls, xml_rules.Context(RFC, TODAY, lists=[listed]))
        self.assertEqual([issue.text for issue in found[U[1]]], ["Proveedor en la lista 69-B: presunto"])
        self.assertNotIn(U[2], found)  # con sentencia favorable no se señala
        big = {"subtotal": "20001.37", "vat": "3200.22"}
        xmls = [xml_rules.read(self.write(U[index], invoice(U[index], issuer, **big)), RFC) for index, issuer in ((3, "CCC010101CCC"), (4, "DDD010101DDD"))]
        found = xml_rules.check(xmls, xml_rules.Context(RFC, TODAY, bank=[Transfer(TODAY, frozenset(), D(1))]))
        self.assertEqual([issue.key for issues in found.values() for issue in issues], ["duplicate"])

    def test_every_rule_explains_itself(self):
        for key, rule in xml_rules.RULES.items():
            self.assertTrue(rule.name and rule.law and rule.ask, key)
            self.assertIn(rule.group, xml_rules.GROUPS)
            self.assertIn(rule.level, xml_rules.LEVELS)


class SealTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "PRUEBA")])
        now = datetime.now(timezone.utc)
        cls.certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(cls.key.public_key()).serial_number(1)
                           .not_valid_before(now).not_valid_after(now + timedelta(days=2)).sign(cls.key, hashes.SHA256()))

    def test_seal(self):
        text = base64.b64encode(self.certificate.public_bytes(serialization.Encoding.DER)).decode()
        root = etree.fromstring(invoice(U[1], change=((' Version="4.0"', f' Version="4.0" Sello="x" Certificado="{text}"'),)).encode())
        original = xml_rules._original_string(root)
        self.assertTrue(original.startswith("||4.0|2026-11-05T10:00:00|"), original)
        root.set("Sello", base64.b64encode(self.key.sign(original.encode(), padding.PKCS1v15(), hashes.SHA256())).decode())
        self.assertIs(xml_rules.check_seal(root), True)
        root.set("Total", "9999.00")
        self.assertIs(xml_rules.check_seal(root), False)  # alguien cambió el importe
        root.set("Certificado", "AAAA")
        self.assertIsNone(xml_rules.check_seal(root))


class PrepareTests(unittest.TestCase):
    def test_the_seal_sheet_is_read_again_if_it_fails(self):
        real, calls = etree.parse, []

        def parse(*args):
            calls.append(args)
            if len(calls) == 1:
                etree.fromstring("<a:b/>")  # el error que da libxml2 cuando otro hilo está leyendo
            return real(*args)

        with mock.patch.object(xml_rules.etree, "parse", parse), mock.patch.object(xml_rules.time, "sleep"):
            xml_rules.prepare_seal()
        self.assertEqual((len(calls), xml_rules._SEAL.transform is not None), (2, True))


class ReviewTests(Folder):
    NOTICE = f"8|{U[5]}\r\n9|{COMPANY}\r\n10|UNO &amp; DOS\r\n11|{RFC}\r\n12|EMPRESA\r\n13|2026-11-08T10:13:05\r\n16|$1,300.00\r\n17|Ingreso\r\n19|Cancelado\r\n"

    def test_files_that_are_not_cfdi(self):
        self.write("web", "<!DOCTYPE html><html xmlns='http://www.w3.org/1999/xhtml'><head/></html>")
        self.write(U[5], self.NOTICE)
        self.write("vacio", "")
        rows = {row.xml.path.stem: row for row in self.load().rows}
        self.assertEqual(rows["web"].wrong, "No es un CFDI: el archivo es una página web, no un XML")
        self.assertEqual((rows["web"].state, rows["vacio"].state), (xml_review.FIX, xml_review.FIX))
        notice = rows[U[5]]  # el SAT manda este texto cuando la factura está cancelada
        self.assertEqual((notice.state, notice.wrong, notice.xml.issuer_name, notice.total), (xml_review.CANCELLED, "", "UNO & DOS", 1300))

    def test_cancelled(self):
        self.write(U[1], invoice(U[1], form="99"))
        self.write(U[2], invoice(U[2]))
        related = '<cfdi:CfdiRelacionados TipoRelacion="04"><cfdi:CfdiRelacionado UUID="%s"/></cfdi:CfdiRelacionados><cfdi:Emisor ' % U[2]
        self.write(U[3], invoice(U[3], change=(("<cfdi:Emisor ", related), (' Fecha="', ' Serie="A" Folio="7" Fecha="'))))
        self.metadata([(U[1], "2026-11-09 08:00:00"), (U[2], "2026-11-09 08:00:00"), (U[3], "")])
        review = self.load(bank_files=[self.book([(U[2], datetime(2026, 11, 10))])])
        rows = {row.xml.uuid: row for row in review.rows}
        self.assertEqual((rows[U[1]].state, rows[U[1]].issues), (xml_review.CANCELLED, []))  # ya no importa qué traía mal
        self.assertEqual(rows[U[2]].state, xml_review.FIX)
        self.assertEqual(rows[U[2]].wrong, "Cancelada en el SAT y pagada: cancelada el 09/11/2026, en Bancos se pagó el 10/11/2026 por 1,160.00; la sustituye A7 del 05/11/2026")
        self.assertEqual((rows[U[3]].sat, rows[U[50]].sat), (xml_review.VALID, xml_review.NO_METADATA))

    def test_accept_one_or_supplier(self):
        for index in (1, 2):
            self.write(U[index], invoice(U[index], PERSON, key="80121600", form="99" if index == 2 else None, subtotal=f"{index}00.00", vat=f"{index * 16}.00"))
        accepted = xml_review.Accepted(self.notes)
        rows = {row.xml.uuid: row for row in self.load().rows}
        accepted.accept(rows[U[2]], "Es refacción, no servicio", supplier=True)
        rows = {row.xml.uuid: row for row in self.load().rows}
        self.assertEqual((rows[U[1]].state, rows[U[1]].note), (xml_review.ACCEPTED, "Es refacción, no servicio"))
        self.assertEqual([issue.key for issue in rows[U[2]].issues], ["pue_99"])  # lo que incumple se acepta una por una
        xml_review.Accepted(self.notes).accept(rows[U[2]], "Pagada con transferencia")
        rows = {row.xml.uuid: row for row in self.load().rows}
        self.assertEqual(rows[U[2]].state, xml_review.ACCEPTED)
        xml_review.Accepted(self.notes).undo(rows[U[2]])
        self.assertEqual({row.xml.uuid: row.state for row in self.load().rows if row.xml.uuid in (U[1], U[2])}, {U[1]: xml_review.REVIEW, U[2]: xml_review.FIX})

    def test_only_reads_what_changed(self):
        self.load()
        reads = []
        original = xml_rules.read
        self.addCleanup(setattr, xml_rules, "read", original)
        xml_rules.read = lambda path, *rest: reads.append(path.name) or original(path, *rest)
        self.load()
        self.assertEqual(reads, [])
        path = self.write(U[50], invoice(U[50], form="99", subtotal="50.00", vat="8.00"))
        os.utime(path, (time.time() + 5, time.time() + 5))
        self.assertEqual(self.keys(), {U[50]: ["pue_99"]})
        self.assertEqual(reads, [f"{U[50]}.xml"])
        self.cache.path.write_bytes(b"no es una base de datos" * 100)  # dañada: se lee de los archivos
        self.assertEqual(len(self.load().rows), 4)
        self.assertEqual(len(reads), 5)
        self.load()
        self.assertEqual(len(reads), 5)  # y se volvió a formar

    def test_news_copies_and_years(self):
        self.write(U[1], invoice(U[1], day="2025-12-20", method="PPD"), "2025-12")
        self.write("copia", invoice(U[50], subtotal="50.00", vat="8.00"))
        since = time.time() + 100
        self.assertFalse(any(row.is_new for row in self.load(since=since).rows))
        folder = self.base / "Recibidos" / RFC
        self.assertEqual((xml_review.years_since(folder, since), xml_review.years_since(folder, 0)), ([], [2025, 2026]))
        review = self.load(since=0)
        self.assertEqual((len(review.rows), review.copies), (4, 1))
        self.assertTrue(all(row.is_new for row in review.rows))
        self.assertEqual([row.xml.uuid for row in self.load(year=2025).rows], [U[1]])

    def test_issued_are_only_listed(self):
        self.write(U[1], invoice(U[1], RFC, form="99"), side="Emitidos")
        self.metadata([(U[1], "")], "Emitidos")
        row, = self.load(side="Emitidos").rows
        self.assertEqual((row.state, row.issues, row.sat), (xml_review.UNCHECKED, [], xml_review.VALID))

    def test_without_stamp(self):
        text = invoice(U[1])
        start, end = text.index("<cfdi:Complemento>"), text.index("</cfdi:Complemento>") + len("</cfdi:Complemento>")
        self.write("SIN-TIMBRE", text[:start] + text[end:])
        row, = (row for row in self.load().rows if row.xml.path.stem == "SIN-TIMBRE")
        self.assertEqual((row.state, row.wrong), ("Corregir", "Sin timbre fiscal"))

    def test_warns_about_the_month_of_the_diot(self):
        self.write(U[1], invoice(U[1], day="2025-12-20", method="PPD", form="03"), "2025-12")  # se paga en noviembre
        self.write(U[2], payment(U[2], U[1]))
        self.write(U[3], invoice(U[3], form="99", day="2026-10-05"), "2026-10")  # de otro mes
        cfdis, _ = diot.collect(self.base / "Recibidos" / RFC, RFC, workers=2)
        sheet = diot.build(cfdis, RFC, "2026-11")
        rows = xml_review.of_worksheet(self.load(), sheet)
        self.assertEqual(xml_review.warning(rows), "1 factura(s) del mes están por corregir en «XML Descargados»: PPD con forma de pago distinta de 99 (1).")
        next(entry for entry in sheet.entries if entry.invoice == U[1]).enters = False
        self.assertEqual(xml_review.warning(xml_review.of_worksheet(self.load(), sheet)), "")

    def test_warning_and_excel(self):
        self.write(U[1], invoice(U[1], form="99"))
        self.write(U[2], invoice(U[2], use="G02", subtotal="12.00", vat="1.92"))
        rows = self.load().rows
        self.assertEqual(xml_review.warning(rows), "1 factura(s) del mes están por corregir en «XML Descargados»: PUE con forma de pago 99 (1).")
        self.assertEqual(xml_review.warning([row for row in rows if row.state == xml_review.OK]), "")
        book = load_workbook(xml_review.write_excel(rows, "Prueba", self.base / "salida" / "x.xlsx", ["Nota"]))
        self.assertEqual(book.sheetnames, ["Resumen", "Por corregir", "Por revisar", "Con observaciones", "Qué pedir", "Todos"])
        self.assertEqual([cell.value for cell in book["Por corregir"][1]][:6], ["Estatus", "Qué está mal", "Detalle", "Fecha", "Proveedor", "Total"])
        self.assertEqual([book[name].max_row for name in book.sheetnames[1:]], [2, 2, 1, 2, 7])
        self.assertIn(book["Qué pedir"]["C2"].value, xml_rules.CATALOG)
        self.assertTrue(re.search("PUE", book["Qué pedir"]["D2"].value))


if __name__ == "__main__":
    unittest.main()

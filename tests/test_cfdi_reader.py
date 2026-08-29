from __future__ import annotations

import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from models.cfdi import CfdiConcept, CfdiDocument, CfdiParty
from sat.cfdi_reader import CfdiReader


CFDI_XML = """<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante
    xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
    xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital"
    Version="4.0"
    Serie="A"
    Folio="1001"
    Fecha="2026-08-24T10:30:00"
    TipoDeComprobante="I"
    Moneda="MXN"
    SubTotal="1000.00"
    Descuento="0.00"
    Total="1160.00">

    <cfdi:Emisor
        Rfc="AAA010101AAA"
        Nombre="PROVEEDOR DE PRUEBA" />

    <cfdi:Receptor
        Rfc="BBB010101BBB"
        Nombre="EMPRESA RECEPTORA" />

    <cfdi:Complemento>
        <tfd:TimbreFiscalDigital
            UUID="12345678-1234-1234-1234-123456789012"
            Version="1.1" />
    </cfdi:Complemento>

</cfdi:Comprobante>
"""


class TestCfdiReader(unittest.TestCase):
    """Pruebas del lector básico de CFDI."""

    def test_reads_basic_cfdi_40(self) -> None:
        reader = CfdiReader()

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "cfdi.xml"

            xml_path.write_text(
                CFDI_XML,
                encoding="utf-8",
            )

            document = reader.read(
                xml_path
            )

        self.assertIsInstance(
            document,
            CfdiDocument,
        )

        self.assertEqual(
            document.version,
            "4.0",
        )

        self.assertEqual(
            document.uuid,
            "12345678-1234-1234-1234-123456789012",
        )

        self.assertEqual(
            document.series,
            "A",
        )

        self.assertEqual(
            document.folio,
            "1001",
        )

        self.assertEqual(
            document.issue_date,
            datetime(
                2026,
                8,
                24,
                10,
                30,
            ),
        )

        self.assertEqual(
            document.document_type,
            "I",
        )

        self.assertEqual(
            document.currency,
            "MXN",
        )

        self.assertEqual(
            document.subtotal,
            Decimal("1000.00"),
        )

        self.assertEqual(
            document.discount,
            Decimal("0.00"),
        )

        self.assertEqual(
            document.total,
            Decimal("1160.00"),
        )

        self.assertEqual(
            document.issuer.rfc,
            "AAA010101AAA",
        )

        self.assertEqual(
            document.issuer.name,
            "PROVEEDOR DE PRUEBA",
        )

        self.assertEqual(
            document.receiver.rfc,
            "BBB010101BBB",
        )

        self.assertEqual(
            document.receiver.name,
            "EMPRESA RECEPTORA",
        )

    def test_reads_payment_information(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            '    TipoDeComprobante="I"',
            '    TipoDeComprobante="I"\n'
            '    FormaPago="03"\n'
            '    MetodoPago="PUE"',
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "with-payment.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            document = reader.read(
                xml_path
            )

        self.assertEqual(
            document.payment_form,
            "03",
        )

        self.assertEqual(
            document.payment_method,
            "PUE",
        )

    def test_missing_xml_is_rejected(self) -> None:
        reader = CfdiReader()

        with self.assertRaisesRegex(
            RuntimeError,
            "El archivo XML no existe.",
        ):
            reader.read(
                Path("archivo-que-no-existe.xml")
            )

    def test_malformed_xml_is_rejected(self) -> None:
        reader = CfdiReader()

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "malformed.xml"

            xml_path.write_text(
                "<cfdi:Comprobante>",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "El archivo XML no es válido.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_issuer_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Emisor
        Rfc="AAA010101AAA"
        Nombre="PROVEEDOR DE PRUEBA" />
""",
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-issuer.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "El CFDI no contiene Emisor.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_receiver_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Receptor
        Rfc="BBB010101BBB"
        Nombre="EMPRESA RECEPTORA" />
""",
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-receiver.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "El CFDI no contiene Receptor.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_timbre_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Complemento>
        <tfd:TimbreFiscalDigital
            UUID="12345678-1234-1234-1234-123456789012"
            Version="1.1" />
    </cfdi:Complemento>
""",
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-timbre.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "El CFDI no contiene Timbre Fiscal Digital.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_issue_date_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            '    Fecha="2026-08-24T10:30:00"',
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-date.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                RuntimeError,
                "El CFDI no contiene Fecha.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_uuid_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            '            UUID="12345678-1234-1234-1234-123456789012"',
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-uuid.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                ValueError,
                "El uuid es obligatorio.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_issuer_rfc_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            '        Rfc="AAA010101AAA"',
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-issuer-rfc.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                ValueError,
                "El RFC es obligatorio.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_issuer_name_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            '        Nombre="PROVEEDOR DE PRUEBA"',
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-issuer-name.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                ValueError,
                "El nombre es obligatorio.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_receiver_rfc_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            '        Rfc="BBB010101BBB"',
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-receiver-rfc.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                ValueError,
                "El RFC es obligatorio.",
            ):
                reader.read(
                    xml_path
                )

    def test_missing_receiver_name_is_rejected(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            '        Nombre="EMPRESA RECEPTORA"',
            "",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "without-receiver-name.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                ValueError,
                "El nombre es obligatorio.",
            ):
                reader.read(
                    xml_path
                )

    def test_reads_concept_from_cfdi_40(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Complemento>""",
            """    <cfdi:Conceptos>
        <cfdi:Concepto
            ClaveProdServ="10101504"
            Cantidad="2.00"
            ClaveUnidad="H87"
            Unidad="Pieza"
            Descripcion="PRODUCTO DE PRUEBA"
            ValorUnitario="500.00"
            Importe="1000.00"
            Descuento="0.00" />
    </cfdi:Conceptos>

    <cfdi:Complemento>""",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "with-concept.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            document = reader.read(
                xml_path
            )

        self.assertEqual(
            len(document.concepts),
            1,
        )

        concept = document.concepts[0]

        self.assertIsInstance(
            concept,
            CfdiConcept,
        )

        self.assertEqual(
            concept.product_service_code,
            "10101504",
        )

        self.assertEqual(
            concept.quantity,
            Decimal("2.00"),
        )

        self.assertEqual(
            concept.unit_code,
            "H87",
        )

        self.assertEqual(
            concept.unit,
            "Pieza",
        )

        self.assertEqual(
            concept.description,
            "PRODUCTO DE PRUEBA",
        )

        self.assertEqual(
            concept.unit_value,
            Decimal("500.00"),
        )

        self.assertEqual(
            concept.amount,
            Decimal("1000.00"),
        )

        self.assertEqual(
            concept.discount,
            Decimal("0.00"),
        )

    def test_reads_multiple_concepts_from_cfdi_40(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Complemento>""",
            """    <cfdi:Conceptos>
        <cfdi:Concepto
            ClaveProdServ="10101504"
            Cantidad="2.00"
            ClaveUnidad="H87"
            Unidad="Pieza"
            Descripcion="PRODUCTO UNO"
            ValorUnitario="500.00"
            Importe="1000.00"
            Descuento="0.00" />

        <cfdi:Concepto
            ClaveProdServ="10101505"
            Cantidad="3.00"
            ClaveUnidad="KGM"
            Unidad="Kilogramo"
            Descripcion="PRODUCTO DOS"
            ValorUnitario="100.00"
            Importe="300.00"
            Descuento="10.00" />
    </cfdi:Conceptos>

    <cfdi:Complemento>""",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "with-multiple-concepts.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            document = reader.read(
                xml_path
            )

        self.assertEqual(
            len(document.concepts),
            2,
        )

        first_concept = document.concepts[0]

        self.assertEqual(
            first_concept.product_service_code,
            "10101504",
        )

        self.assertEqual(
            first_concept.quantity,
            Decimal("2.00"),
        )

        self.assertEqual(
            first_concept.description,
            "PRODUCTO UNO",
        )

        self.assertEqual(
            first_concept.amount,
            Decimal("1000.00"),
        )

        second_concept = document.concepts[1]

        self.assertEqual(
            second_concept.product_service_code,
            "10101505",
        )

        self.assertEqual(
            second_concept.quantity,
            Decimal("3.00"),
        )

        self.assertEqual(
            second_concept.unit_code,
            "KGM",
        )

        self.assertEqual(
            second_concept.unit,
            "Kilogramo",
        )

        self.assertEqual(
            second_concept.description,
            "PRODUCTO DOS",
        )

        self.assertEqual(
            second_concept.unit_value,
            Decimal("100.00"),
        )

        self.assertEqual(
            second_concept.amount,
            Decimal("300.00"),
        )

        self.assertEqual(
            second_concept.discount,
            Decimal("10.00"),
        )

    def test_reads_transferred_iva_from_concept(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Complemento>""",
            """    <cfdi:Conceptos>
        <cfdi:Concepto
            ClaveProdServ="10101504"
            Cantidad="2.00"
            ClaveUnidad="H87"
            Unidad="Pieza"
            Descripcion="PRODUCTO CON IVA"
            ValorUnitario="500.00"
            Importe="1000.00"
            Descuento="0.00">

            <cfdi:Impuestos>
                <cfdi:Traslados>
                    <cfdi:Traslado
                        Base="1000.00"
                        Impuesto="002"
                        TipoFactor="Tasa"
                        TasaOCuota="0.160000"
                        Importe="160.00" />
                </cfdi:Traslados>
            </cfdi:Impuestos>

        </cfdi:Concepto>
    </cfdi:Conceptos>

    <cfdi:Complemento>""",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "with-iva.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            document = reader.read(
                xml_path
            )

        self.assertEqual(
            len(document.concepts),
            1,
        )

        concept = document.concepts[0]

        self.assertEqual(
            concept.product_service_code,
            "10101504",
        )

        self.assertEqual(
            concept.quantity,
            Decimal("2.00"),
        )

        self.assertEqual(
            concept.description,
            "PRODUCTO CON IVA",
        )

        self.assertEqual(
            concept.amount,
            Decimal("1000.00"),
        )

        self.assertEqual(
            concept.transferred_tax_base,
            Decimal("1000.00"),
        )

        self.assertEqual(
            concept.transferred_tax_rate,
            Decimal("0.160000"),
        )

        self.assertEqual(
            concept.transferred_tax_amount,
            Decimal("160.00"),
        )

    def test_reads_withheld_tax_from_concept(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Complemento>""",
            """    <cfdi:Conceptos>
        <cfdi:Concepto
            ClaveProdServ="10101504"
            Cantidad="2.00"
            ClaveUnidad="H87"
            Unidad="Pieza"
            Descripcion="PRODUCTO CON RETENCION"
            ValorUnitario="500.00"
            Importe="1000.00"
            Descuento="0.00"
        >
            <cfdi:Impuestos>
                <cfdi:Retenciones>
                    <cfdi:Retencion
                        Base="1000.00"
                        Impuesto="001"
                        TipoFactor="Tasa"
                        TasaOCuota="0.100000"
                        Importe="100.00"
                    />
                </cfdi:Retenciones>
            </cfdi:Impuestos>
        </cfdi:Concepto>
    </cfdi:Conceptos>

    <cfdi:Complemento>""",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "with-withheld-tax.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            document = reader.read(
                xml_path
            )

        self.assertEqual(
            len(document.concepts),
            1,
        )

        concept = document.concepts[0]

        self.assertEqual(
            len(concept.withheld_taxes),
            1,
        )

        tax = concept.withheld_taxes[0]

        self.assertEqual(
            tax.tax_code,
            "001",
        )

        self.assertEqual(
            tax.factor_type,
            "Tasa",
        )

        self.assertEqual(
            tax.base,
            Decimal("1000.00"),
        )

        self.assertEqual(
            tax.rate,
            Decimal("0.100000"),
        )

        self.assertEqual(
            tax.amount,
            Decimal("100.00"),
        )

    def test_reads_multiple_transferred_taxes_from_concept(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Complemento>""",
            """    <cfdi:Conceptos>
        <cfdi:Concepto
            ClaveProdServ="10101504"
            Cantidad="2.00"
            ClaveUnidad="H87"
            Unidad="Pieza"
            Descripcion="PRODUCTO CON DOS IMPUESTOS"
            ValorUnitario="500.00"
            Importe="1000.00"
            Descuento="0.00">

            <cfdi:Impuestos>
                <cfdi:Traslados>
                    <cfdi:Traslado
                        Base="1000.00"
                        Impuesto="002"
                        TipoFactor="Tasa"
                        TasaOCuota="0.160000"
                        Importe="160.00" />

                    <cfdi:Traslado
                        Base="1000.00"
                        Impuesto="003"
                        TipoFactor="Tasa"
                        TasaOCuota="0.080000"
                        Importe="80.00" />
                </cfdi:Traslados>
            </cfdi:Impuestos>

        </cfdi:Concepto>
    </cfdi:Conceptos>

    <cfdi:Complemento>""",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "with-multiple-taxes.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            document = reader.read(
                xml_path
            )

        self.assertEqual(
            len(document.concepts),
            1,
        )

        concept = document.concepts[0]

        self.assertEqual(
            len(concept.transferred_taxes),
            2,
        )

        self.assertEqual(
            concept.transferred_taxes[0].tax_code,
            "002",
        )

        self.assertEqual(
            concept.transferred_taxes[0].base,
            Decimal("1000.00"),
        )

        self.assertEqual(
            concept.transferred_taxes[0].rate,
            Decimal("0.160000"),
        )

        self.assertEqual(
            concept.transferred_taxes[0].amount,
            Decimal("160.00"),
        )

        self.assertEqual(
            concept.transferred_taxes[1].tax_code,
            "003",
        )

        self.assertEqual(
            concept.transferred_taxes[1].base,
            Decimal("1000.00"),
        )

        self.assertEqual(
            concept.transferred_taxes[1].rate,
            Decimal("0.080000"),
        )

        self.assertEqual(
            concept.transferred_taxes[1].amount,
            Decimal("80.00"),
        )

    def test_reads_multiple_withheld_taxes_from_concept(self) -> None:
        reader = CfdiReader()

        xml = CFDI_XML.replace(
            """    <cfdi:Complemento>""",
            """    <cfdi:Conceptos>
        <cfdi:Concepto
            ClaveProdServ="10101504"
            Cantidad="2.00"
            ClaveUnidad="H87"
            Unidad="Pieza"
            Descripcion="PRODUCTO CON MULTIPLES RETENCIONES"
            ValorUnitario="500.00"
            Importe="1000.00"
            Descuento="0.00"
        >
            <cfdi:Impuestos>
                <cfdi:Retenciones>
                    <cfdi:Retencion
                        Base="1000.00"
                        Impuesto="001"
                        TipoFactor="Tasa"
                        TasaOCuota="0.100000"
                        Importe="100.00"
                    />
                    <cfdi:Retencion
                        Base="1000.00"
                        Impuesto="002"
                        TipoFactor="Tasa"
                        TasaOCuota="0.040000"
                        Importe="40.00"
                    />
                </cfdi:Retenciones>
            </cfdi:Impuestos>
        </cfdi:Concepto>
    </cfdi:Conceptos>

    <cfdi:Complemento>""",
        )

        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "with-multiple-withheld-taxes.xml"

            xml_path.write_text(
                xml,
                encoding="utf-8",
            )

            document = reader.read(
                xml_path
            )

        self.assertEqual(
            len(document.concepts),
            1,
        )

        concept = document.concepts[0]

        self.assertEqual(
            len(concept.withheld_taxes),
            2,
        )

        first_tax = concept.withheld_taxes[0]

        self.assertEqual(
            first_tax.tax_code,
            "001",
        )

        self.assertEqual(
            first_tax.factor_type,
            "Tasa",
        )

        self.assertEqual(
            first_tax.base,
            Decimal("1000.00"),
        )

        self.assertEqual(
            first_tax.rate,
            Decimal("0.100000"),
        )

        self.assertEqual(
            first_tax.amount,
            Decimal("100.00"),
        )

        second_tax = concept.withheld_taxes[1]

        self.assertEqual(
            second_tax.tax_code,
            "002",
        )

        self.assertEqual(
            second_tax.factor_type,
            "Tasa",
        )

        self.assertEqual(
            second_tax.base,
            Decimal("1000.00"),
        )

        self.assertEqual(
            second_tax.rate,
            Decimal("0.040000"),
        )

        self.assertEqual(
            second_tax.amount,
            Decimal("40.00"),
        )
if __name__ == "__main__":
    unittest.main()
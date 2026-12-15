from __future__ import annotations

import unittest
from datetime import datetime
from decimal import Decimal

from models.cfdi import CfdiConcept, CfdiDocument, CfdiParty


class TestCfdiDocument(unittest.TestCase):

    def _issuer(self) -> CfdiParty:
        return CfdiParty(
            rfc="AAA010101AAA",
            name="PROVEEDOR DE PRUEBA",
        )

    def _receiver(self) -> CfdiParty:
        return CfdiParty(
            rfc="BBB010101BBB",
            name="EMPRESA RECEPTORA",
        )

    def test_creates_basic_cfdi_document(self) -> None:
        document = CfdiDocument(
            version="4.0",
            uuid="12345678-1234-1234-1234-123456789012",
            series="A",
            folio="1001",
            issue_date=datetime(
                2026,
                8,
                24,
                10,
                30,
            ),
            document_type="I",
            currency="MXN",
            subtotal=Decimal("1000.00"),
            discount=Decimal("0.00"),
            total=Decimal("1160.00"),
            issuer=self._issuer(),
            receiver=self._receiver(),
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

    def test_document_contains_payment_information(self) -> None:
        document = CfdiDocument(
            version="4.0",
            uuid="12345678-1234-1234-1234-123456789012",
            series="A",
            folio="1001",
            issue_date=datetime(
                2026,
                8,
                24,
                10,
                30,
            ),
            document_type="I",
            currency="MXN",
            subtotal=Decimal("1000.00"),
            discount=Decimal("0.00"),
            total=Decimal("1160.00"),
            issuer=self._issuer(),
            receiver=self._receiver(),
            payment_form="03",
            payment_method="PUE",
        )

        self.assertEqual(
            document.payment_form,
            "03",
        )

        self.assertEqual(
            document.payment_method,
            "PUE",
        )

    def test_rejects_empty_uuid(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El uuid es obligatorio.",
        ):
            CfdiDocument(
                version="4.0",
                uuid="",
                series="A",
                folio="1001",
                issue_date=datetime(
                    2026,
                    8,
                    24,
                    10,
                    30,
                ),
                document_type="I",
                currency="MXN",
                subtotal=Decimal("1000.00"),
                discount=Decimal("0.00"),
                total=Decimal("1160.00"),
                issuer=self._issuer(),
                receiver=self._receiver(),
            )

    def test_rejects_empty_version(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La versión es obligatoria.",
        ):
            CfdiDocument(
                version="",
                uuid="12345678-1234-1234-1234-123456789012",
                series="A",
                folio="1001",
                issue_date=datetime(
                    2026,
                    8,
                    24,
                    10,
                    30,
                ),
                document_type="I",
                currency="MXN",
                subtotal=Decimal("1000.00"),
                discount=Decimal("0.00"),
                total=Decimal("1160.00"),
                issuer=self._issuer(),
                receiver=self._receiver(),
            )

    def test_rejects_empty_document_type(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El tipo de comprobante es obligatorio.",
        ):
            CfdiDocument(
                version="4.0",
                uuid="12345678-1234-1234-1234-123456789012",
                series="A",
                folio="1001",
                issue_date=datetime(
                    2026,
                    8,
                    24,
                    10,
                    30,
                ),
                document_type="",
                currency="MXN",
                subtotal=Decimal("1000.00"),
                discount=Decimal("0.00"),
                total=Decimal("1160.00"),
                issuer=self._issuer(),
                receiver=self._receiver(),
            )

    def test_rejects_empty_currency(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La moneda es obligatoria.",
        ):
            CfdiDocument(
                version="4.0",
                uuid="12345678-1234-1234-1234-123456789012",
                series="A",
                folio="1001",
                issue_date=datetime(
                    2026,
                    8,
                    24,
                    10,
                    30,
                ),
                document_type="I",
                currency="",
                subtotal=Decimal("1000.00"),
                discount=Decimal("0.00"),
                total=Decimal("1160.00"),
                issuer=self._issuer(),
                receiver=self._receiver(),
            )

    def test_document_contains_issuer_and_receiver(
        self,
    ) -> None:
        issuer = CfdiParty(
            rfc="AAA010101AAA",
            name="PROVEEDOR DE PRUEBA",
        )

        receiver = CfdiParty(
            rfc="BBB010101BBB",
            name="EMPRESA RECEPTORA",
        )

        document = CfdiDocument(
            version="4.0",
            uuid="12345678-1234-1234-1234-123456789012",
            series="A",
            folio="1001",
            issue_date=datetime(
                2026,
                8,
                24,
                10,
                30,
            ),
            document_type="I",
            currency="MXN",
            subtotal=Decimal("1000.00"),
            discount=Decimal("0.00"),
            total=Decimal("1160.00"),
            issuer=issuer,
            receiver=receiver,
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

    def test_rejects_empty_party_rfc(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El RFC es obligatorio.",
        ):
            CfdiParty(
                rfc="",
                name="PROVEEDOR DE PRUEBA",
            )

    def test_rejects_empty_party_name(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El nombre es obligatorio.",
        ):
            CfdiParty(
                rfc="AAA010101AAA",
                name="",
            )

    def test_document_contains_concepts(self) -> None:
        concept = CfdiConcept(
            product_service_code="10101504",
            quantity=Decimal("2.00"),
            unit_code="H87",
            unit="Pieza",
            description="PRODUCTO DE PRUEBA",
            unit_value=Decimal("500.00"),
            amount=Decimal("1000.00"),
            discount=Decimal("0.00"),
        )

        document = CfdiDocument(
            version="4.0",
            uuid="12345678-1234-1234-1234-123456789012",
            series="A",
            folio="100",
            issue_date=datetime(
                2026,
                8,
                24,
                10,
                30,
            ),
            document_type="I",
            currency="MXN",
            subtotal=Decimal("1000.00"),
            discount=Decimal("0.00"),
            total=Decimal("1160.00"),
            issuer=self._issuer(),
            receiver=self._receiver(),
            concepts=(concept,),
        )

        self.assertEqual(
            len(document.concepts),
            1,
        )

        self.assertIs(
            document.concepts[0],
            concept,
        )
    def test_document_contains_multiple_concepts(self) -> None:
        concept1 = CfdiConcept(
            product_service_code="10101504",
            quantity=Decimal("2.00"),
            unit_code="H87",
            unit="Pieza",
            description="PRODUCTO UNO",
            unit_value=Decimal("500.00"),
            amount=Decimal("1000.00"),
            discount=Decimal("0.00"),
        )

        concept2 = CfdiConcept(
            product_service_code="10101505",
            quantity=Decimal("3.00"),
            unit_code="H87",
            unit="Pieza",
            description="PRODUCTO DOS",
            unit_value=Decimal("100.00"),
            amount=Decimal("300.00"),
            discount=Decimal("10.00"),
        )

        document = CfdiDocument(
            version="4.0",
            uuid="12345678-1234-1234-1234-123456789012",
            series="A",
            folio="100",
            issue_date=datetime(
                2026,
                8,
                24,
                10,
                30,
            ),
            document_type="I",
            currency="MXN",
            subtotal=Decimal("1300.00"),
            discount=Decimal("10.00"),
            total=Decimal("1496.40"),
            issuer=self._issuer(),
            receiver=self._receiver(),
            concepts=(
                concept1,
                concept2,
            ),
        )

        self.assertEqual(
            len(document.concepts),
            2,
        )

        self.assertIs(
            document.concepts[0],
            concept1,
        )

        self.assertIs(
            document.concepts[1],
            concept2,
        )

if __name__ == "__main__":
    unittest.main()
from __future__ import annotations

import unittest
from decimal import Decimal

from models.cfdi import CfdiConcept


class TestCfdiConcept(unittest.TestCase):

    def test_creates_basic_cfdi_concept(self) -> None:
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

    def test_rejects_empty_product_service_code(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La clave de producto o servicio es obligatoria.",
        ):
            CfdiConcept(
                product_service_code="",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
            )

    def test_rejects_empty_unit_code(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La clave de unidad es obligatoria.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="",
                unit="Pieza",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
            )

    def test_rejects_empty_unit(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La unidad es obligatoria.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
            )

    def test_rejects_empty_description(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La descripción es obligatoria.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="Pieza",
                description="",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
            )

    def test_rejects_zero_quantity(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La cantidad debe ser mayor que cero.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("0.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("500.00"),
                amount=Decimal("0.00"),
                discount=Decimal("0.00"),
            )

    def test_rejects_negative_quantity(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La cantidad debe ser mayor que cero.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("-1.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
            )

    def test_rejects_negative_unit_value(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El valor unitario no puede ser negativo.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("-500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
            )

    def test_rejects_negative_amount(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El importe no puede ser negativo.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("500.00"),
                amount=Decimal("-1000.00"),
                discount=Decimal("0.00"),
            )

    def test_rejects_negative_discount(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El descuento no puede ser negativo.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("-1.00"),
            )

if __name__ == "__main__":
    unittest.main()
from __future__ import annotations

import unittest
from decimal import Decimal

from models.cfdi import CfdiConcept, CfdiWithheldTax


class TestCfdiConcept(unittest.TestCase):
    """Pruebas del modelo de concepto CFDI."""

    def _concept(self) -> CfdiConcept:
        return CfdiConcept(
            product_service_code="10101504",
            quantity=Decimal("2.00"),
            unit_code="H87",
            unit="Pieza",
            description="PRODUCTO DE PRUEBA",
            unit_value=Decimal("500.00"),
            amount=Decimal("1000.00"),
            discount=Decimal("0.00"),
        )

    def test_creates_basic_cfdi_concept(self) -> None:
        concept = self._concept()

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
                quantity=Decimal("0"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO DE PRUEBA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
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
                discount=Decimal("-10.00"),
            )

    def test_reads_transferred_iva(self) -> None:
        concept = CfdiConcept(
            product_service_code="10101504",
            quantity=Decimal("2.00"),
            unit_code="H87",
            unit="Pieza",
            description="PRODUCTO CON IVA",
            unit_value=Decimal("500.00"),
            amount=Decimal("1000.00"),
            discount=Decimal("0.00"),
            transferred_tax_base=Decimal("1000.00"),
            transferred_tax_rate=Decimal("0.160000"),
            transferred_tax_amount=Decimal("160.00"),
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

    def test_rejects_negative_transferred_tax_base(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La base del impuesto trasladado no puede ser negativa.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO CON IVA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
                transferred_tax_base=Decimal("-1000.00"),
                transferred_tax_rate=Decimal("0.160000"),
                transferred_tax_amount=Decimal("160.00"),
            )

    def test_rejects_negative_transferred_tax_rate(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La tasa del impuesto trasladado no puede ser negativa.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO CON IVA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
                transferred_tax_base=Decimal("1000.00"),
                transferred_tax_rate=Decimal("-0.160000"),
                transferred_tax_amount=Decimal("160.00"),
            )

    def test_rejects_negative_transferred_tax_amount(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El importe del impuesto trasladado no puede ser negativo.",
        ):
            CfdiConcept(
                product_service_code="10101504",
                quantity=Decimal("2.00"),
                unit_code="H87",
                unit="Pieza",
                description="PRODUCTO CON IVA",
                unit_value=Decimal("500.00"),
                amount=Decimal("1000.00"),
                discount=Decimal("0.00"),
                transferred_tax_base=Decimal("1000.00"),
                transferred_tax_rate=Decimal("0.160000"),
                transferred_tax_amount=Decimal("-160.00"),
            )
    def test_reads_withheld_tax(self) -> None:
        concept = CfdiConcept(
            product_service_code="10101504",
            quantity=Decimal("2.00"),
            unit_code="H87",
            unit="Pieza",
            description="PRODUCTO CON RETENCIÓN",
            unit_value=Decimal("500.00"),
            amount=Decimal("1000.00"),
            discount=Decimal("0.00"),
            withheld_taxes=(
                CfdiWithheldTax(
                    tax_code="001",
                    factor_type="Tasa",
                    base=Decimal("1000.00"),
                    rate=Decimal("0.100000"),
                    amount=Decimal("100.00"),
                ),
            ),
        )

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

    def test_rejects_negative_withheld_tax_base(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La base del impuesto retenido no puede ser negativa.",
        ):
            CfdiWithheldTax(
                tax_code="001",
                factor_type="Tasa",
                base=Decimal("-1000.00"),
                rate=Decimal("0.100000"),
                amount=Decimal("100.00"),
            )

    def test_rejects_negative_withheld_tax_rate(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "La tasa del impuesto retenido no puede ser negativa.",
        ):
            CfdiWithheldTax(
                tax_code="001",
                factor_type="Tasa",
                base=Decimal("1000.00"),
                rate=Decimal("-0.100000"),
                amount=Decimal("100.00"),
            )

    def test_rejects_negative_withheld_tax_amount(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "El importe del impuesto retenido no puede ser negativo.",
        ):
            CfdiWithheldTax(
                tax_code="001",
                factor_type="Tasa",
                base=Decimal("1000.00"),
                rate=Decimal("0.100000"),
                amount=Decimal("-100.00"),
            )

if __name__ == "__main__":
    unittest.main()

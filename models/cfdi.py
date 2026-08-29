"""
===============================================================================
SAT Downloader Pro
Archivo    : models/cfdi.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(slots=True)
class CfdiParty:
    """Representa al emisor o receptor de un CFDI."""

    rfc: str
    name: str

    def __post_init__(self) -> None:
        if not self.rfc.strip():
            raise ValueError(
                "El RFC es obligatorio."
            )

        if not self.name.strip():
            raise ValueError(
                "El nombre es obligatorio."
            )


@dataclass(slots=True)
class CfdiTransferredTax:
    """Representa un impuesto trasladado de un concepto CFDI."""

    tax_code: str
    factor_type: str
    base: Decimal
    rate: Decimal
    amount: Decimal

    def __post_init__(self) -> None:
        if not self.tax_code.strip():
            raise ValueError(
                "La clave del impuesto trasladado es obligatoria."
            )

        if not self.factor_type.strip():
            raise ValueError(
                "El tipo de factor del impuesto trasladado es obligatorio."
            )

        if self.base < Decimal("0"):
            raise ValueError(
                "La base del impuesto trasladado no puede ser negativa."
            )

        if self.rate < Decimal("0"):
            raise ValueError(
                "La tasa del impuesto trasladado no puede ser negativa."
            )

        if self.amount < Decimal("0"):
            raise ValueError(
                "El importe del impuesto trasladado no puede ser negativo."
            )


@dataclass(slots=True)
class CfdiWithheldTax:
    """Representa un impuesto retenido de un concepto CFDI."""

    tax_code: str
    factor_type: str
    base: Decimal
    rate: Decimal
    amount: Decimal

    def __post_init__(self) -> None:
        if not self.tax_code.strip():
            raise ValueError(
                "La clave del impuesto retenido es obligatoria."
            )

        if not self.factor_type.strip():
            raise ValueError(
                "El tipo de factor del impuesto retenido es obligatorio."
            )

        if self.base < Decimal("0"):
            raise ValueError(
                "La base del impuesto retenido no puede ser negativa."
            )

        if self.rate < Decimal("0"):
            raise ValueError(
                "La tasa del impuesto retenido no puede ser negativa."
            )

        if self.amount < Decimal("0"):
            raise ValueError(
                "El importe del impuesto retenido no puede ser negativo."
            )


@dataclass(slots=True)
class CfdiConcept:
    """Representa un concepto de un CFDI."""

    product_service_code: str
    quantity: Decimal
    unit_code: str
    unit: str
    description: str
    unit_value: Decimal
    amount: Decimal
    discount: Decimal
    transferred_tax_base: Decimal = Decimal("0.00")
    transferred_tax_rate: Decimal = Decimal("0.00")
    transferred_tax_amount: Decimal = Decimal("0.00")
    transferred_taxes: tuple[CfdiTransferredTax, ...] = ()
    withheld_taxes: tuple[CfdiWithheldTax, ...] = ()

    def __post_init__(self) -> None:
        if not self.product_service_code.strip():
            raise ValueError(
                "La clave de producto o servicio es obligatoria."
            )

        if not self.unit_code.strip():
            raise ValueError(
                "La clave de unidad es obligatoria."
            )

        if not self.unit.strip():
            raise ValueError(
                "La unidad es obligatoria."
            )

        if not self.description.strip():
            raise ValueError(
                "La descripción es obligatoria."
            )

        if self.quantity <= Decimal("0"):
            raise ValueError(
                "La cantidad debe ser mayor que cero."
            )

        if self.unit_value < Decimal("0"):
            raise ValueError(
                "El valor unitario no puede ser negativo."
            )

        if self.amount < Decimal("0"):
            raise ValueError(
                "El importe no puede ser negativo."
            )

        if self.discount < Decimal("0"):
            raise ValueError(
                "El descuento no puede ser negativo."
            )

        if self.transferred_tax_base < Decimal("0"):
            raise ValueError(
                "La base del impuesto trasladado no puede ser negativa."
            )

        if self.transferred_tax_rate < Decimal("0"):
            raise ValueError(
                "La tasa del impuesto trasladado no puede ser negativa."
            )

        if self.transferred_tax_amount < Decimal("0"):
            raise ValueError(
                "El importe del impuesto trasladado no puede ser negativo."
            )


@dataclass(slots=True)
class CfdiDocument:
    """Representa los datos básicos de un CFDI."""

    version: str
    uuid: str
    series: str
    folio: str
    issue_date: datetime
    document_type: str
    currency: str
    subtotal: Decimal
    discount: Decimal
    total: Decimal
    issuer: CfdiParty
    receiver: CfdiParty
    payment_form: str = ""
    payment_method: str = ""
    concepts: tuple[CfdiConcept, ...] = ()

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError(
                "La versión es obligatoria."
            )

        if not self.uuid.strip():
            raise ValueError(
                "El uuid es obligatorio."
            )

        if not self.document_type.strip():
            raise ValueError(
                "El tipo de comprobante es obligatorio."
            )

        if not self.currency.strip():
            raise ValueError(
                "La moneda es obligatoria."
            )
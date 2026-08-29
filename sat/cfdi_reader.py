"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/cfdi_reader.py
Versión    : 1.0.0
Autor      : Luis Castruita
===============================================================================
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

from models.cfdi import (
    CfdiConcept,
    CfdiDocument,
    CfdiParty,
    CfdiTransferredTax,
    CfdiWithheldTax,
)


class CfdiReader:
    """Lee la información básica de un CFDI 4.0."""

    CFDI_NAMESPACE = {
        "cfdi": "http://www.sat.gob.mx/cfd/4",
        "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital",
    }

    def read(
        self,
        xml_path: Path,
    ) -> CfdiDocument:
        """Lee un archivo XML y construye un CfdiDocument."""

        if not xml_path.exists():
            raise RuntimeError(
                "El archivo XML no existe."
            )

        if not xml_path.is_file():
            raise RuntimeError(
                "El archivo XML no es un archivo válido."
            )

        try:
            root = ET.parse(
                xml_path
            ).getroot()
        except ET.ParseError as exc:
            raise RuntimeError(
                "El archivo XML no es válido."
            ) from exc

        version = root.attrib.get(
            "Version",
            "",
        )

        uuid = self._read_uuid(
            root
        )

        issue_date = self._parse_datetime(
            root.attrib.get(
                "Fecha",
                "",
            )
        )

        issuer_element = root.find(
            "cfdi:Emisor",
            self.CFDI_NAMESPACE,
        )

        if issuer_element is None:
            raise RuntimeError(
                "El CFDI no contiene Emisor."
            )

        receiver_element = root.find(
            "cfdi:Receptor",
            self.CFDI_NAMESPACE,
        )

        if receiver_element is None:
            raise RuntimeError(
                "El CFDI no contiene Receptor."
            )

        issuer = CfdiParty(
            rfc=issuer_element.attrib.get(
                "Rfc",
                "",
            ),
            name=issuer_element.attrib.get(
                "Nombre",
                "",
            ),
        )

        receiver = CfdiParty(
            rfc=receiver_element.attrib.get(
                "Rfc",
                "",
            ),
            name=receiver_element.attrib.get(
                "Nombre",
                "",
            ),
        )

        concepts = self._read_concepts(
            root
        )

        return CfdiDocument(
            version=version,
            uuid=uuid,
            series=root.attrib.get(
                "Serie",
                "",
            ),
            folio=root.attrib.get(
                "Folio",
                "",
            ),
            issue_date=issue_date,
            document_type=root.attrib.get(
                "TipoDeComprobante",
                "",
            ),
            currency=root.attrib.get(
                "Moneda",
                "",
            ),
            payment_form=root.attrib.get(
                "FormaPago",
                "",
            ),
            payment_method=root.attrib.get(
                "MetodoPago",
                "",
            ),
            subtotal=self._parse_decimal(
                root.attrib.get(
                    "SubTotal",
                    "0",
                )
            ),
            discount=self._parse_decimal(
                root.attrib.get(
                    "Descuento",
                    "0",
                )
            ),
            total=self._parse_decimal(
                root.attrib.get(
                    "Total",
                    "0",
                )
            ),
            issuer=issuer,
            receiver=receiver,
            concepts=concepts,
        )

    def _read_concepts(
        self,
        root: ET.Element,
    ) -> tuple[CfdiConcept, ...]:
        """Lee todos los conceptos del CFDI."""

        concepts_element = root.find(
            "cfdi:Conceptos",
            self.CFDI_NAMESPACE,
        )

        if concepts_element is None:
            return ()

        concepts: list[CfdiConcept] = []

        for concept_element in concepts_element.findall(
            "cfdi:Concepto",
            self.CFDI_NAMESPACE,
        ):
            transferred_taxes = self._read_transferred_taxes(
                concept_element
            )
            withheld_taxes = self._read_withheld_taxes(
                concept_element
            )
            tax_base = Decimal("0.00")
            tax_rate = Decimal("0.00")
            tax_amount = Decimal("0.00")

            for tax in transferred_taxes:
                if tax.tax_code == "002":
                    tax_base = tax.base
                    tax_rate = tax.rate
                    tax_amount = tax.amount
                    break

            concepts.append(
                CfdiConcept(
                    product_service_code=concept_element.attrib.get(
                        "ClaveProdServ",
                        "",
                    ),
                    quantity=self._parse_decimal(
                        concept_element.attrib.get(
                            "Cantidad",
                            "0",
                        )
                    ),
                    unit_code=concept_element.attrib.get(
                        "ClaveUnidad",
                        "",
                    ),
                    unit=concept_element.attrib.get(
                        "Unidad",
                        "",
                    ),
                    description=concept_element.attrib.get(
                        "Descripcion",
                        "",
                    ),
                    unit_value=self._parse_decimal(
                        concept_element.attrib.get(
                            "ValorUnitario",
                            "0",
                        )
                    ),
                    amount=self._parse_decimal(
                        concept_element.attrib.get(
                            "Importe",
                            "0",
                        )
                    ),
                    discount=self._parse_decimal(
                        concept_element.attrib.get(
                            "Descuento",
                            "0",
                        )
                    ),
                    transferred_tax_base=tax_base,
                    transferred_tax_rate=tax_rate,
                    transferred_tax_amount=tax_amount,
                    transferred_taxes=tuple(
                        transferred_taxes
                    ),
                    withheld_taxes=tuple(
                        withheld_taxes
                    ),
                )
            )

        return tuple(
            concepts
        )

    def _read_transferred_taxes(
        self,
        concept_element: ET.Element,
    ) -> list[CfdiTransferredTax]:
        """Lee todos los impuestos trasladados de un concepto."""

        taxes: list[CfdiTransferredTax] = []

        tax_elements = concept_element.findall(
            "cfdi:Impuestos/cfdi:Traslados/cfdi:Traslado",
            self.CFDI_NAMESPACE,
        )

        for tax_element in tax_elements:
            taxes.append(
                CfdiTransferredTax(
                    tax_code=tax_element.attrib.get(
                        "Impuesto",
                        "",
                    ),
                    factor_type=tax_element.attrib.get(
                        "TipoFactor",
                        "",
                    ),
                    base=self._parse_decimal(
                        tax_element.attrib.get(
                            "Base",
                            "0",
                        )
                    ),
                    rate=self._parse_decimal(
                        tax_element.attrib.get(
                            "TasaOCuota",
                            "0",
                        )
                    ),
                    amount=self._parse_decimal(
                        tax_element.attrib.get(
                            "Importe",
                            "0",
                        )
                    ),
                )
            )

        return taxes

    def _read_withheld_taxes(
        self,
        concept_element: ET.Element,
    ) -> list[CfdiWithheldTax]:
        """Lee todos los impuestos retenidos de un concepto."""

        taxes: list[CfdiWithheldTax] = []

        tax_elements = concept_element.findall(
            "cfdi:Impuestos/cfdi:Retenciones/cfdi:Retencion",
            self.CFDI_NAMESPACE,
        )

        for tax_element in tax_elements:
            taxes.append(
                CfdiWithheldTax(
                    tax_code=tax_element.attrib.get(
                        "Impuesto",
                        "",
                    ),
                    factor_type=tax_element.attrib.get(
                        "TipoFactor",
                        "",
                    ),
                    base=self._parse_decimal(
                        tax_element.attrib.get(
                            "Base",
                            "0",
                        )
                    ),
                    rate=self._parse_decimal(
                        tax_element.attrib.get(
                            "TasaOCuota",
                            "0",
                        )
                    ),
                    amount=self._parse_decimal(
                        tax_element.attrib.get(
                            "Importe",
                            "0",
                        )
                    ),
                )
            )

        return taxes

    def _read_uuid(
        self,
        root: ET.Element,
    ) -> str:
        """Obtiene el UUID desde el Timbre Fiscal Digital."""

        timbre = root.find(
            ".//tfd:TimbreFiscalDigital",
            self.CFDI_NAMESPACE,
        )

        if timbre is None:
            raise RuntimeError(
                "El CFDI no contiene Timbre Fiscal Digital."
            )

        return timbre.attrib.get(
            "UUID",
            "",
        )

    def _parse_datetime(
        self,
        value: str,
    ) -> datetime:
        """Convierte la fecha del CFDI a datetime."""

        if not value.strip():
            raise RuntimeError(
                "El CFDI no contiene Fecha."
            )

        try:
            return datetime.fromisoformat(
                value
            )
        except ValueError as exc:
            raise RuntimeError(
                "La Fecha del CFDI no es válida."
            ) from exc

    def _parse_decimal(
        self,
        value: str,
    ) -> Decimal:
        """Convierte un importe del CFDI a Decimal."""

        try:
            return Decimal(
                value
            )
        except Exception as exc:
            raise RuntimeError(
                "El importe del CFDI no es válido."
            ) from exc
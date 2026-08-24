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

from models.cfdi import CfdiDocument, CfdiParty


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
        )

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
"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/portal_download.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Descarga masiva por el portal del SAT: consulta día por día, baja los
    XML que todavía no están y los guarda en las mismas carpetas que el
    servicio web (Recibidos|Emitidos\\RFC\\AAAA-MM\\uuid.xml).

    Los CFDI cancelados no tienen XML en el portal: se cuentan aparte.
===============================================================================
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Callable

from database.download_store import DownloadStore, StoredCfdi
from models.enums import DocumentType, DownloadDirection
from sat.portal_client import PortalClient, PortalError, PortalSessionExpired
from sat.xml_organizer import XmlOrganizer

PACKAGE_ID = "portal"


@dataclass(slots=True)
class PortalSummary:
    found: int = 0
    new: int = 0
    already: int = 0
    cancelled: int = 0
    failed: list[str] = field(default_factory=list)
    capped_days: list[str] = field(default_factory=list)


def day_ranges(start: date, end: date, now: datetime) -> list[tuple[datetime, datetime]]:
    """Un rango por día; el día de hoy llega hasta la hora actual."""

    ranges = []
    day = start
    while day <= end:
        first = datetime.combine(day, time(0, 0, 0))
        last = datetime.combine(day, time(23, 59, 59))
        if day >= now.date():
            last = now.replace(microsecond=0)
        if last > first:
            ranges.append((first, last))
        day += timedelta(days=1)
    return ranges


_EFFECT = {
    DocumentType.INGRESO: "ingreso",
    DocumentType.EGRESO: "egreso",
    DocumentType.TRASLADO: "traslado",
    DocumentType.NOMINA: "nomina",
    DocumentType.PAGO: "pago",
}


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.strip().lower())
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def matches(row, direction: DownloadDirection, document_type, counterpart: str) -> bool:
    """¿El renglón del portal pasa los filtros de tipo y RFC de la contraparte?"""

    if document_type is not None and _plain(row.effect) != _EFFECT[document_type]:
        return False
    if counterpart:
        other = row.issuer_rfc if direction is DownloadDirection.RECEIVED else row.receiver_rfc
        if other.strip().upper() != counterpart.strip().upper():
            return False
    return True


def download_period(
    client: PortalClient,
    store: DownloadStore,
    organizer: XmlOrganizer,
    rfc: str,
    start: date,
    end: date,
    directions: list[DownloadDirection],
    progress: Callable[[str], None] = lambda _: None,
    cancelled: Callable[[], bool] = lambda: False,
    now: datetime | None = None,
    document_type: DocumentType | None = None,
    counterpart: str = "",
) -> PortalSummary:
    now = now or datetime.now()
    summary = PortalSummary()
    names = {DownloadDirection.RECEIVED: "recibidos", DownloadDirection.ISSUED: "emitidos"}

    for direction in directions:
        for first, last in day_ranges(start, end, now):
            if cancelled():
                return summary
            progress(f"Consultando {names[direction]} del {first:%d/%m/%Y}…")
            rows, capped = client.search_day(direction, first, last)
            rows = [
                row for row in rows if matches(row, direction, document_type, counterpart)
            ]
            if capped:
                summary.capped_days.append(f"{first:%d/%m/%Y}")
            summary.found += len(rows)

            pending = []
            for row in rows:
                if row.cancelled or not row.xml_url:
                    summary.cancelled += 1
                    continue
                issued = row.issued_at or first
                target = organizer.cfdi_path(rfc, direction, issued, row.uuid)
                if target.exists():
                    summary.already += 1
                    continue
                pending.append(row)

            for number, row in enumerate(pending, 1):
                if cancelled():
                    return summary
                progress(
                    f"Bajando {names[direction]} del {first:%d/%m/%Y}: {number} de {len(pending)}…"
                )
                try:
                    content = client.download_xml(row.xml_url)
                except PortalSessionExpired:
                    raise
                except (PortalError, OSError) as error:
                    summary.failed.append(f"{row.uuid}: {error}")
                    continue

                result = organizer.save_xml(content, f"{row.uuid}.xml", rfc, direction)
                for saved in result.cfdis:
                    store.add_cfdi(
                        StoredCfdi(
                            uuid=saved.info.uuid,
                            rfc=rfc,
                            direction=direction,
                            issue_date=saved.info.issue_date,
                            issuer_rfc=saved.info.issuer_rfc,
                            receiver_rfc=saved.info.receiver_rfc,
                            path=str(saved.path),
                            package_id=PACKAGE_ID,
                            saved_at=datetime.now(),
                        )
                    )
                    if saved.is_new:
                        summary.new += 1
                    else:
                        summary.already += 1
                if result.unsorted:
                    summary.failed.append(f"{row.uuid}: el XML no se pudo leer")

    return summary

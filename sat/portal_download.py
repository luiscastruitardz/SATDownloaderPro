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
from pathlib import Path
from typing import Callable

from database.download_store import DownloadStore, StoredCfdi
from models.enums import DocumentType, DownloadDirection, RequestType
from sat.portal_client import (
    PortalClient,
    PortalError,
    PortalSessionExpired,
    PortalStopped,
    PortalUnavailable,
)
from sat.xml_organizer import XmlOrganizer, _write_new, metadata_excel_beside

PACKAGE_ID = "portal"


@dataclass(slots=True)
class PortalSummary:
    found: int = 0
    new: int = 0
    already: int = 0
    cancelled: int = 0
    failed: list[str] = field(default_factory=list)
    capped_days: list[str] = field(default_factory=list)
    metadata_files: list[Path] = field(default_factory=list)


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


METADATA_HEADER = (
    "Uuid~RfcEmisor~NombreEmisor~RfcReceptor~NombreReceptor~PacCertifico~FechaEmision~"
    "FechaCertificacionSat~Monto~EfectoComprobante~Estatus~FechaCancelacion"
)

_EFFECT_LETTER = {"ingreso": "I", "egreso": "E", "traslado": "T", "nomina": "N", "pago": "P"}


def _sat_datetime(value: datetime | None) -> str:
    return f"{value:%Y-%m-%d %H:%M:%S}" if value else ""


def _amount(text: str) -> str:
    cleaned = text.replace("$", "").replace(",", "").strip()
    return cleaned


def metadata_text(rows) -> str:
    """Renglones del portal en el mismo formato que la metadata del servicio web."""

    lines = [METADATA_HEADER]
    for row in sorted(rows, key=lambda item: (item.issued_at or datetime.min, item.uuid)):
        lines.append(
            "~".join(
                (
                    row.uuid.upper(),
                    row.issuer_rfc,
                    row.issuer_name,
                    row.receiver_rfc,
                    row.receiver_name,
                    row.pac,
                    _sat_datetime(row.issued_at),
                    _sat_datetime(row.certified_at),
                    _amount(row.total),
                    _EFFECT_LETTER.get(_plain(row.effect), row.effect),
                    "0" if row.cancelled else "1",
                    _sat_datetime(row.cancelled_at),
                )
            )
        )
    return "\r\n".join(lines) + "\r\n"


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
    metadata: bool = False,
) -> PortalSummary:
    now = now or datetime.now()
    summary = PortalSummary()
    names = {DownloadDirection.RECEIVED: "recibidos", DownloadDirection.ISSUED: "emitidos"}

    for direction in directions:
        # Metadata: un solo archivo con todos los días del periodo pedido.
        months: dict[str, list] = {}  # un solo grupo: todo el periodo
        try:
            _direction_days(
                client, store, organizer, rfc, direction, start, end, now, summary, names,
                progress, cancelled, document_type, counterpart, metadata, months,
            )
        except PortalStopped:
            return summary
        finally:
            for (first_day, last_day, rows) in months.values():
                if not rows:
                    continue
                # En la carpeta del último mes del periodo pedido.
                target = organizer.metadata_folder(rfc, direction, last_day) / (
                    f"portal_{first_day:%Y-%m-%d}_al_{last_day:%Y-%m-%d}_{now:%H%M%S}.txt"
                )
                _write_new(target, metadata_text(rows).encode("utf-8"))
                summary.metadata_files.append(target)
                excel = metadata_excel_beside(target)
                if excel:
                    summary.metadata_files.append(excel)
        if cancelled():
            return summary

    return summary


def _direction_days(
    client, store, organizer, rfc, direction, start, end, now, summary, names,
    progress, cancelled, document_type, counterpart, metadata, months,
) -> None:
    for first, last in day_ranges(start, end, now):
        if cancelled():
            return
        progress(f"Consultando {names[direction]} del {first:%d/%m/%Y}…")
        rows, capped = client.search_day(direction, first, last)
        rows = [
            row for row in rows if matches(row, direction, document_type, counterpart)
        ]
        if capped:
            summary.capped_days.append(f"{first:%d/%m/%Y}")
        summary.found += len(rows)
        whole_day = not (capped or document_type or counterpart)
        kind = RequestType.METADATA if metadata else RequestType.XML

        if metadata:
            summary.cancelled += sum(1 for row in rows if row.cancelled)
            group = months.setdefault("periodo", [first, first, []])
            group[1] = first
            group[2].extend(rows)
            if whole_day:
                store.mark_covered(rfc, direction, kind, first.date(), last, len(rows), "portal")
            continue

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

        unanswered = False
        for number, row in enumerate(pending, 1):
            if cancelled():
                return
            progress(
                f"Bajando {names[direction]} del {first:%d/%m/%Y}: {number} de {len(pending)}…"
            )
            try:
                content = client.download_xml(row.xml_url)
            except PortalSessionExpired:
                raise
            except PortalUnavailable as error:
                # Uno solo puede ser problema de ese XML; dos seguidos, del portal.
                if unanswered:
                    raise
                unanswered = True
                summary.failed.append(f"{row.uuid}: {error}")
                continue
            except (PortalError, OSError) as error:
                summary.failed.append(f"{row.uuid}: {error}")
                continue

            unanswered = False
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
                whole_day = False

        if whole_day and not any(
            problem.split(":")[0] in {row.uuid for row in pending} for problem in summary.failed
        ):
            store.mark_covered(rfc, direction, kind, first.date(), last, len(rows), "portal")

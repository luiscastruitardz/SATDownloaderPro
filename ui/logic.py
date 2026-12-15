"""
===============================================================================
SAT Downloader Pro
Archivo    : ui/logic.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Cálculos de las pantallas que no dependen de Qt (y por eso se prueban
    solos): periodos rápidos, partir periodos por mes, cobertura de XML por
    mes y textos.
===============================================================================
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from models.enums import DownloadDirection, RequestType
from sat.download_flow import SAT_LIFETIME_LIMIT, fingerprint
from sat.request_manager import DownloadParameters, RequestManager

MONTHS_SHORT = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
MONTHS_LONG = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "octubre", "noviembre", "diciembre",
)

SIDE_FOLDER = {DownloadDirection.RECEIVED: "Recibidos", DownloadDirection.ISSUED: "Emitidos"}

# Los archivos de marca que deja DM4 pesan ~300 bytes; un CFDI real, más.
MIN_XML_BYTES = 600


# ----------------------------------------------------------------------
# Periodos
# ----------------------------------------------------------------------


def presets(today: date) -> dict[str, tuple[date, date]]:
    yesterday = today - timedelta(days=1)
    first = today.replace(day=1)
    last_month_end = first - timedelta(days=1)
    return {
        "Hoy": (today, today),
        "Ayer": (yesterday, yesterday),
        "Últimos 7 días": (today - timedelta(days=7), yesterday),
        "Este mes": (first, yesterday) if today.day > 1 else (yesterday, yesterday),
        "Mes anterior": (last_month_end.replace(day=1), last_month_end),
    }


def split_by_month(start: date, end: date) -> list[tuple[date, date]]:
    """Un periodo largo en pedazos de un mes calendario."""

    if end < start:
        raise ValueError("La fecha final es anterior a la inicial.")

    pieces = []
    current = start
    while current <= end:
        next_month = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
        piece_end = min(end, next_month - timedelta(days=1))
        pieces.append((current, piece_end))
        current = piece_end + timedelta(days=1)
    return pieces


def period_end(day: date, now: datetime) -> datetime:
    """
    Fin del periodo de un día: 23:59:59, o un minuto antes de ahora si es
    hoy (el SAT no acepta una fecha final en el futuro).
    """

    if day >= now.date():
        return (now - timedelta(minutes=1)).replace(second=0, microsecond=0)
    return datetime.combine(day, time(23, 59, 59))


def build_requests(
    rfc: str,
    start: date,
    end: date,
    directions: list[DownloadDirection],
    request_type: RequestType,
    now: datetime | None = None,
) -> list[DownloadParameters]:
    now = now or datetime.now()
    manager = RequestManager()
    requests = []
    for direction in directions:
        for piece_start, piece_end in split_by_month(start, end):
            start_at = datetime.combine(piece_start, time(0, 0, 0))
            end_at = period_end(piece_end, now)
            if end_at <= start_at:
                continue  # hoy apenas empieza: todavía no hay nada que pedir
            requests.append(
                manager.create_request(
                    DownloadParameters(
                        rfc=rfc,
                        start=start_at,
                        end=end_at,
                        direction=direction,
                        request_type=request_type,
                    )
                )
            )
    return requests


def uses_left(store, parameters: DownloadParameters) -> int:
    return max(SAT_LIFETIME_LIMIT - store.count_fingerprint(fingerprint(parameters)), 0)


def retry_parameters(stored) -> DownloadParameters:
    """
    Los mismos datos de una solicitud atorada, con el final un segundo
    antes: el SAT la toma como solicitud nueva.
    """

    return DownloadParameters(
        rfc=stored.rfc,
        start=stored.start_at,
        end=stored.end_at - timedelta(seconds=1),
        direction=stored.direction,
        request_type=stored.request_type,
    )


# ----------------------------------------------------------------------
# Cobertura
# ----------------------------------------------------------------------


def last_months(today: date, count: int = 12) -> list[str]:
    months = []
    year, month = today.year, today.month
    for _ in range(count):
        months.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return list(reversed(months))


def count_xml(folder: Path) -> int:
    try:
        with os.scandir(folder) as entries:
            return sum(
                1
                for entry in entries
                if entry.name.lower().endswith(".xml")
                and entry.is_file()
                and entry.stat().st_size >= MIN_XML_BYTES
            )
    except OSError:
        return 0


def coverage(base: Path, rfc: str, months: list[str]) -> dict[tuple[str, str], int]:
    """(lado, "AAAA-MM") -> cuántos XML hay en la carpeta de ese mes."""

    return {
        (side, month): count_xml(base / side / rfc / month)
        for side in SIDE_FOLDER.values()
        for month in months
    }


def month_label(month: str, long: bool = False) -> str:
    year, number = month.split("-")
    names = MONTHS_LONG if long else MONTHS_SHORT
    return f"{names[int(number) - 1]} {year if long else year[2:]}"


# ----------------------------------------------------------------------
# Textos
# ----------------------------------------------------------------------


def greeting(now: datetime) -> str:
    if now.hour < 12:
        return "Buenos días"
    if now.hour < 19:
        return "Buenas tardes"
    return "Buenas noches"


def fmt_date(value: date | datetime | None) -> str:
    return value.strftime("%d/%m/%Y") if value else ""


def fmt_datetime(value: datetime | None) -> str:
    return value.strftime("%d/%m/%Y %H:%M") if value else ""


def relative_day(value: datetime | None, now: datetime) -> str:
    if value is None:
        return ""
    days = (value.date() - now.date()).days
    hour = value.strftime("%H:%M")
    if days == 0:
        return f"hoy {hour}"
    if days == 1:
        return f"mañana {hour}"
    if days == -1:
        return f"ayer {hour}"
    return fmt_datetime(value)


@dataclass(slots=True)
class FielSummary:
    rfc: str
    name: str
    valid_until: date | None

    def days_left(self, today: date) -> int | None:
        return (self.valid_until - today).days if self.valid_until else None


def describe_request(stored) -> str:
    side = SIDE_FOLDER[stored.direction]
    kind = "XML" if stored.request_type is RequestType.XML else "Metadata"
    if stored.start_at.date() == stored.end_at.date():
        period = fmt_date(stored.start_at)
    else:
        period = f"{fmt_date(stored.start_at)} – {fmt_date(stored.end_at)}"
    return f"{side} {kind} · {period}"

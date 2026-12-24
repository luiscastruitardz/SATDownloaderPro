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
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from models.enums import DocumentType, DownloadDirection, RequestType, SatRequestState
from sat import download_flow
from sat.request_manager import DownloadParameters, RequestManager
from sat.schedule import ScheduleSettings, next_run_day, runs_on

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
    Fin del periodo de un día: 23:59:59 en días pasados; si es hoy, la hora
    exacta de la solicitud (pedir hasta 23:59:59 sería pedir el futuro).
    """

    if day >= now.date():
        return now.replace(microsecond=0)
    return datetime.combine(day, time(23, 59, 59))


def build_requests(
    rfc: str,
    start: date,
    end: date,
    directions: list[DownloadDirection],
    request_type: RequestType,
    now: datetime | None = None,
    document_type: DocumentType | None = None,
    counterpart: str = "",
) -> list[DownloadParameters]:
    now = now or datetime.now()
    manager = RequestManager()
    requests = []
    for direction in directions:
        # El SAT entrega la metadata de todo el periodo en una solicitud (hasta
        # un millón de renglones); los XML se parten por mes (límite más bajo).
        pieces = (
            [(start, end)] if request_type is RequestType.METADATA else split_by_month(start, end)
        )
        for piece_start, piece_end in pieces:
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
                        document_type=document_type,
                        counterparts=[counterpart] if counterpart else [],
                    )
                )
            )
    return requests


def saved_filters(text: str) -> tuple[DocumentType | None, list[str]]:
    """Tipo y RFC de contraparte a partir del texto guardado de una solicitud."""

    document_type, counterparts = None, []
    for part in (text or "").split(";"):
        part = part.strip()
        if part.startswith("Tipo "):
            try:
                document_type = DocumentType(part[5:].strip())
            except ValueError:
                pass
        elif part.startswith("RFC "):
            counterparts = [item.strip() for item in part[4:].split(",") if item.strip()]
    return document_type, counterparts


TYPE_NAMES = {
    DocumentType.INGRESO: "Ingreso",
    DocumentType.EGRESO: "Egreso",
    DocumentType.TRASLADO: "Traslado",
    DocumentType.NOMINA: "Nómina",
    DocumentType.PAGO: "Pago",
}


def uses_left(store, parameters: DownloadParameters) -> int:
    return download_flow.uses_left(store, parameters)


def retry_parameters(stored) -> DownloadParameters:
    """
    Los mismos datos de una solicitud atorada, con el final un segundo
    antes: el SAT la toma como solicitud nueva.
    """

    document_type, counterparts = saved_filters(getattr(stored, "filters", ""))
    return DownloadParameters(
        rfc=stored.rfc,
        start=stored.start_at,
        end=stored.end_at - timedelta(seconds=1),
        direction=stored.direction,
        request_type=stored.request_type,
        document_type=document_type,
        counterparts=counterparts,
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


def year_months(year: int) -> list[str]:
    return [f"{year:04d}-{month:02d}" for month in range(1, 13)]


def coverage_years(base: Path, rfc: str, today: date) -> list[int]:
    """Años con carpetas de XML (AAAA-MM) de la empresa, del más reciente al más antiguo."""

    years = {today.year}
    for side in SIDE_FOLDER.values():
        folder = base / side / rfc
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    name = entry.name
                    if entry.is_dir() and len(name) == 7 and name[4] == "-" and name[:4].isdigit():
                        years.add(int(name[:4]))
        except OSError:
            continue
    return sorted(years, reverse=True)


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


def next_download(value: datetime, now: datetime) -> str:
    """Próxima corrida útil: Windows también la lanza en domingo, pero ese día no descarga."""

    if not runs_on(value.date()):
        value = datetime.combine(next_run_day(value.date()), value.time())
    return relative_day(value, now)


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
    text = f"{side} {kind} · {period}"
    document_type, counterparts = saved_filters(getattr(stored, "filters", ""))
    if document_type:
        text += f" · {TYPE_NAMES[document_type]}"
    if counterparts:
        text += f" · RFC {', '.join(counterparts)}"
    return text


# ----------------------------------------------------------------------
# Validación por día
# ----------------------------------------------------------------------

COMPLETE = "Completo"
IN_PROGRESS = "En proceso"
PARTIAL = "Parcial"
MISSING = "Sin descargar"
UNCONFIRMED = "Sin confirmar"
"""Hay XML de ese día, pero ninguna descarga registrada lo revisó completo."""
TOMORROW = "Se baja mañana"
MONDAY = "Se baja el lunes"
"""Todavía no le toca: la descarga programada baja hasta el día anterior."""

INTERRUPTED = "Interrumpida"
"""La corrida se cortó (se apagó la computadora o se cerró) antes de terminar."""

_RUN_HEADER = re.compile(r"^===== Descarga programada (\d{2})/(\d{2})/(\d{4}) (\d{2}:\d{2}) =====", re.M)


def log_runs(text: str, rfc: str) -> dict[str, tuple[str, bool]]:
    """
    Corridas programadas según la bitácora (para días antes del registro en
    la base): {'AAAA-MM-DD': (hora de la primera corrida, terminó sin pendientes)}.
    """

    runs: dict[str, tuple[str, bool]] = {}
    headers = list(_RUN_HEADER.finditer(text or ""))
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        block = text[header.end():end]
        if f"== {rfc} ==" not in block:
            continue
        day = f"{header.group(3)}-{header.group(2)}-{header.group(1)}"
        ok = "no quedan solicitudes pendientes" in block and f"No se puede usar la e.firma de {rfc}" not in block
        if day in runs:
            runs[day] = (runs[day][0], runs[day][1] or ok)
        else:
            runs[day] = (header.group(4), ok)
    return runs


@dataclass(slots=True)
class DayCheck:
    day: date
    run: str
    run_ok: bool | None
    received: str
    issued: str
    received_count: int
    issued_count: int
    detail: str


def _day_state(store_requests, covered, direction, day: date, now: datetime) -> tuple[str, str]:
    """Estado de un día para recibidos o emitidos XML y quién lo cubrió."""

    first = datetime.combine(day, time(0, 0, 0))
    last = datetime.combine(day, time(23, 59, 58))  # «Pedir de nuevo» termina 1 s antes
    if day >= now.date():
        last = now - timedelta(hours=1)

    portal_until = covered.get((direction, RequestType.XML, day.isoformat()))
    if portal_until and portal_until >= last:
        return COMPLETE, "portal"

    state = None
    for request in store_requests:
        if request.direction is not direction or request.request_type is not RequestType.XML:
            continue
        document_type, counterparts = saved_filters(request.filters)
        if document_type or counterparts:
            continue  # una descarga filtrada no cubre el día completo
        if request.start_at > first or request.end_at < last:
            continue
        if request.state in (SatRequestState.DOWNLOADED, SatRequestState.EMPTY):
            return COMPLETE, "WebService"
        if request.state.is_open:
            state = IN_PROGRESS
    if state:
        return state, "WebService"
    if portal_until:
        return PARTIAL, "portal"
    return MISSING, ""


def day_history(
    store, rfc: str, today: date, now: datetime | None = None, days: int = 30, log_text: str = "",
    scheduled: ScheduleSettings | None = None,
) -> list[DayCheck]:
    """
    Últimos días, del más reciente al más antiguo: corrida programada y cobertura.

    scheduled: la descarga programada, si está encendida; con ella se sabe qué
    días todavía no toca bajar.
    """

    def automatic(direction) -> bool:
        return (
            scheduled is not None
            and rfc in scheduled.rfcs
            and (direction.value, RequestType.XML.value) in [tuple(kind) for kind in scheduled.kinds]
        )

    def missing(direction, day: date, count: int) -> str:
        """Lo que se dice de un día sin descargar."""

        run_day = next_run_day(day)
        if run_day > today and automatic(direction):
            return TOMORROW if (run_day - today).days == 1 else MONDAY
        return UNCONFIRMED if count else MISSING

    now = now or datetime.now()
    since = today - timedelta(days=days - 1)
    runs = store.scheduled_runs(rfc, since)
    from_log = log_runs(log_text, rfc)
    covered = store.covered_days(rfc, since, today)
    counts = store.cfdi_per_day(rfc, since, today)
    requests = store.requests_between(
        rfc, datetime.combine(since, time(0, 0)), datetime.combine(today, time(23, 59, 59))
    )

    checks = []
    for offset in range(days):
        day = today - timedelta(days=offset)
        run = runs.get(day.isoformat())
        if run:
            started = datetime.fromisoformat(run["started_at"])
            # Ninguna corrida pasa de un día a otro: si quedó «Corriendo», se cortó.
            cut = run["result"] == "Corriendo" and day < today
            run_text = f"{started:%H:%M} · {INTERRUPTED if cut else run['result']}"
            run_ok = run["result"] == "Completa"
            detail = run["detail"]
        elif day.isoformat() in from_log:
            hour, ok = from_log[day.isoformat()]
            run_text = f"{hour} · " + ("Completa" if ok else "Corrió") + " (bitácora)"
            run_ok, detail = (True if ok else None), ""
        else:
            run_text = "No corrió" if runs_on(day) else "Domingo, no descarga"
            run_ok, detail = None, ""

        received, received_by = _day_state(requests, covered, DownloadDirection.RECEIVED, day, now)
        issued, issued_by = _day_state(requests, covered, DownloadDirection.ISSUED, day, now)
        received_count = counts.get((DownloadDirection.RECEIVED, day.isoformat()), 0)
        issued_count = counts.get((DownloadDirection.ISSUED, day.isoformat()), 0)
        if received == MISSING:
            received = missing(DownloadDirection.RECEIVED, day, received_count)
        if issued == MISSING:
            issued = missing(DownloadDirection.ISSUED, day, issued_count)
        sources = sorted({item for item in (received_by, issued_by) if item})
        if sources and not detail:
            detail = "Cubierto por " + " y ".join(sources)
        checks.append(
            DayCheck(
                day=day,
                run=run_text,
                run_ok=run_ok,
                received=received,
                issued=issued,
                received_count=received_count,
                issued_count=issued_count,
                detail=detail,
            )
        )
    return checks

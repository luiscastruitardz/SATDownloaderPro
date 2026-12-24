"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/schedule.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Qué pedir en la descarga programada de cada día:

    - Diario: los últimos N días completos (por defecto 3), hasta ayer.
      El emisor tiene hasta 72 horas para timbrar, así que pedir varios
      días hacia atrás alcanza las facturas timbradas tarde. Si la
      computadora estuvo apagada, el periodo se extiende hasta cubrir
      los días que faltaron (máximo MAX_GAP_DAYS).
    - Repaso mensual: a partir del día indicado (por defecto el 5), el mes
      anterior completo, una sola vez.

    - Los domingos no se descarga. El lunes pide un día más hacia atrás,
      para que el viernes no pierda la segunda revisión que tenía en domingo.

    Se hace lo mismo para cada empresa elegida (cada una con su e.firma).

    Nunca repite unos parámetros que ya se pidieron: el SAT solo los acepta
    2 veces de por vida y la segunda se reserva para uso manual.
===============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from models.enums import DownloadDirection, RequestType
from sat.request_manager import DownloadParameters

MAX_GAP_DAYS = 31

DEFAULT_KINDS = (("RECIBIDOS", "XML"),)


@dataclass(slots=True)
class ScheduleSettings:
    rfcs: list[str]
    hour: str = "09:00"
    lookback_days: int = 3
    sweep_day: int = 5
    kinds: list[tuple[str, str]] = field(default_factory=lambda: list(DEFAULT_KINDS))

    def to_dict(self) -> dict:
        return {
            "rfcs": list(self.rfcs),
            "hora": self.hour,
            "dias_atras": self.lookback_days,
            "dia_repaso": self.sweep_day,
            "tipos": [f"{direction}:{kind}" for direction, kind in self.kinds],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ScheduleSettings":
        kinds = [tuple(item.split(":", 1)) for item in data.get("tipos", [])]
        # Las configuraciones de antes guardaban una sola empresa en "rfc".
        rfcs = data.get("rfcs") or ([data["rfc"]] if data.get("rfc") else [])
        return cls(
            rfcs=[rfc.strip().upper() for rfc in rfcs],
            hour=data.get("hora", "09:00"),
            lookback_days=int(data.get("dias_atras", 3)),
            sweep_day=int(data.get("dia_repaso", 5)),
            kinds=kinds or list(DEFAULT_KINDS),
        )

    def validate(self) -> None:
        if not self.rfcs:
            raise ValueError("Elija al menos una empresa.")

        try:
            datetime.strptime(self.hour, "%H:%M")
        except ValueError as error:
            raise ValueError(f"Hora inválida: {self.hour} (use HH:MM)") from error

        if not 1 <= self.lookback_days <= MAX_GAP_DAYS:
            raise ValueError(f"Los días hacia atrás deben ser de 1 a {MAX_GAP_DAYS}.")

        if not 1 <= self.sweep_day <= 28:
            raise ValueError("El día del repaso mensual debe ser del 1 al 28.")

        for direction, kind in self.kinds:
            DownloadDirection(direction)
            RequestType(kind)


@dataclass(slots=True)
class PlannedRequest:
    reason: str
    parameters: DownloadParameters


def _day_start(day: date) -> datetime:
    return datetime.combine(day, time(0, 0, 0))


def _day_end(day: date) -> datetime:
    return datetime.combine(day, time(23, 59, 59))


def previous_month(today: date) -> tuple[date, date]:
    last = today.replace(day=1) - timedelta(days=1)
    return last.replace(day=1), last


def runs_on(day: date) -> bool:
    """¿Ese día corre la descarga programada? Todos menos el domingo."""

    return day.weekday() != 6


def next_run_day(day: date) -> date:
    """Primer día posterior en que corre la descarga: ahí se baja lo de `day`."""

    following = day + timedelta(days=1)
    return following if runs_on(following) else following + timedelta(days=1)


def plan(
    settings: ScheduleSettings,
    rfc: str,
    today: date,
    last_end: dict[tuple[str, str], datetime | None] | None = None,
) -> list[PlannedRequest]:
    """
    Solicitudes de una empresa que tocan hoy, antes de revisar si ya se
    pidieron.

    last_end: por tipo, el fin del último periodo pedido, para cubrir los
    días en que la computadora estuvo apagada.
    """

    last_end = last_end or {}
    yesterday = today - timedelta(days=1)
    planned: list[PlannedRequest] = []

    for direction_value, kind_value in settings.kinds:
        direction = DownloadDirection(direction_value)
        kind = RequestType(kind_value)

        lookback = settings.lookback_days + (0 if runs_on(yesterday) else 1)
        start_day = today - timedelta(days=lookback)
        previous = last_end.get((direction_value, kind_value))

        if previous is not None:
            uncovered = previous.date() + timedelta(days=1)
            earliest = today - timedelta(days=MAX_GAP_DAYS)
            if uncovered < start_day:
                start_day = max(uncovered, earliest)

        planned.append(
            PlannedRequest(
                reason=f"Diaria {start_day:%d/%m} a {yesterday:%d/%m}",
                parameters=DownloadParameters(
                    rfc=rfc,
                    start=_day_start(start_day),
                    end=_day_end(yesterday),
                    direction=direction,
                    request_type=kind,
                ),
            )
        )

        if today.day >= settings.sweep_day:
            first, last = previous_month(today)
            planned.append(
                PlannedRequest(
                    reason=f"Repaso mensual {first:%m/%Y}",
                    parameters=DownloadParameters(
                        rfc=rfc,
                        start=_day_start(first),
                        end=_day_end(last),
                        direction=direction,
                        request_type=kind,
                    ),
                )
            )

    return planned

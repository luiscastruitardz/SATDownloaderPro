"""
===============================================================================
SAT Downloader Pro
Archivo    : core/scheduled_task.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    La tarea del Programador de tareas de Windows que corre la descarga
    diaria (scripts/descarga.py programada).
===============================================================================
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from shared.paths import Paths

TASK_NAME = "SATDownloaderPro - Descarga diaria"
SCRIPT = Paths.ROOT / "scripts" / "descarga.py"

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class TaskError(RuntimeError):
    """Windows no aceptó la operación sobre la tarea programada."""


@dataclass(slots=True)
class TaskStatus:
    exists: bool
    state: str = ""
    next_run: datetime | None = None
    last_run: datetime | None = None
    last_result: int | None = None

    @property
    def last_ok(self) -> bool | None:
        if self.last_run is None or self.last_result is None:
            return None
        return self.last_result == 0


def ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def task_script(hour: str) -> str:
    """Instrucciones de PowerShell que registran la tarea diaria."""

    executable = Path(sys.executable)
    windowless = executable.with_name("pythonw.exe")
    if windowless.is_file():
        executable = windowless

    argument = f'"{SCRIPT}" programada'

    return "; ".join(
        (
            "$ErrorActionPreference = 'Stop'",
            "$accion = New-ScheduledTaskAction"
            f" -Execute {ps_quote(str(executable))}"
            f" -Argument {ps_quote(argument)}"
            f" -WorkingDirectory {ps_quote(str(Paths.ROOT))}",
            f"$hora = New-ScheduledTaskTrigger -Daily -At {ps_quote(hour)}",
            "$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable"
            " -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries"
            " -MultipleInstances IgnoreNew"
            " -ExecutionTimeLimit (New-TimeSpan -Hours 13)",
            f"Register-ScheduledTask -TaskName {ps_quote(TASK_NAME)}"
            " -Action $accion -Trigger $hora -Settings $ajustes"
            " -Description 'Descarga diaria de XML del SAT (SATDownloaderPro)'"
            " -Force | Out-Null",
        )
    )


def run_powershell(command: str) -> str:
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        creationflags=_NO_WINDOW,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()
        raise TaskError(
            "Windows no aceptó la tarea programada: "
            + (detail[0] if detail else f"código {completed.returncode}")
        )
    return completed.stdout


def register(hour: str) -> None:
    run_powershell(task_script(hour))


def unregister() -> None:
    run_powershell(
        f"Unregister-ScheduledTask -TaskName {ps_quote(TASK_NAME)} -Confirm:$false"
    )


def run_now() -> None:
    run_powershell(f"Start-ScheduledTask -TaskName {ps_quote(TASK_NAME)}")


def _parse_date(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    # El Programador devuelve 1999-11-30 cuando nunca ha corrido.
    return None if parsed.year < 2000 else parsed.replace(tzinfo=None)


def status() -> TaskStatus:
    command = (
        f"$t = Get-ScheduledTask -TaskName {ps_quote(TASK_NAME)} -ErrorAction SilentlyContinue; "
        "if ($null -eq $t) { '{}' } else { "
        "$i = $t | Get-ScheduledTaskInfo; "
        "[pscustomobject]@{ estado = [string]$t.State; "
        "siguiente = if ($i.NextRunTime) { $i.NextRunTime.ToString('s') } else { '' }; "
        "ultima = if ($i.LastRunTime) { $i.LastRunTime.ToString('s') } else { '' }; "
        "resultado = $i.LastTaskResult } | ConvertTo-Json -Compress }"
    )
    data = json.loads(run_powershell(command).strip() or "{}")

    if not data:
        return TaskStatus(exists=False)

    last_run = _parse_date(data.get("ultima"))
    return TaskStatus(
        exists=True,
        state=data.get("estado", ""),
        next_run=_parse_date(data.get("siguiente")),
        last_run=last_run,
        last_result=data.get("resultado") if last_run else None,
    )

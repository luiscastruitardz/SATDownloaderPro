"""
===============================================================================
SAT Downloader Pro
Archivo    : scripts/descarga.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Descarga masiva con registro: pide, verifica sola, descarga y acomoda
    los XML en carpetas. Sirve mientras se hacen las pantallas.

Uso (desde la carpeta del proyecto):
    python scripts/descarga.py carpeta "C:\\elcfdi\\DescargaMasiva"
    python scripts/descarga.py solicitar --desde 01/12/2026 --hasta 14/12/2026 --esperar
    python scripts/descarga.py procesar --esperar
    python scripts/descarga.py estado

    La e.firma se toma de certificados\\firma.cer y certificados\\firma.key
    salvo que se indique otra con --cer y --key. La contraseña se pide
    cada vez y no se guarda.
===============================================================================
"""

from __future__ import annotations

import argparse
import getpass
import io
import json
import sys
import time as clock
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from database.download_store import DownloadStore  # noqa: E402
from models.enums import DownloadDirection, RequestType, SatRequestState  # noqa: E402
from prueba_sat import _clean_path, _date, _load_fiel  # noqa: E402
from sat.download_flow import (  # noqa: E402
    DownloadFlow,
    LastAttemptWarning,
    RequestLimitError,
    SatRejectedError,
)
from sat.fiel import FielError  # noqa: E402
from reports import withholdings_excel  # noqa: E402
from reports import issued_payments_excel  # noqa: E402
from reports.payments_excel import collect_payments, write_excel  # noqa: E402
from sat.credential_store import CredentialError, CredentialStore  # noqa: E402
from sat.request_manager import DownloadParameters  # noqa: E402
from sat.schedule import ScheduleSettings, plan, runs_on  # noqa: E402
from sat.sat_gateway import SatAuthenticationError, SatGateway  # noqa: E402
from sat.soap_client import SatServiceError  # noqa: E402
from sat.xml_organizer import XmlOrganizer  # noqa: E402
from shared.paths import Paths  # noqa: E402
from core import consultation, scheduled_task, xml_service  # noqa: E402
from core.workspace import BusyError, Workspace  # noqa: E402

DEFAULT_FOLDER = Paths.DOWNLOADS / "DescargaMasiva"
PACKAGES_FOLDER = Paths.DOWNLOADS / "paquetes"
CREDENTIALS_FILE = Paths.DATA / "efirmas.json"
LOCK_FILE = Paths.DATA / "descarga.lock"
LOG_FILE = Paths.LOGS / "descarga_programada.log"
CONFIG_KEY = "carpeta_cfdi"
SCHEDULE_KEY = "programacion"
TASK_NAME = scheduled_task.TASK_NAME

# La corrida programada deja de esperar al SAT a esta hora; lo pendiente
# se retoma en la corrida del día siguiente.
SCHEDULED_DEADLINE_HOUR = 21

# Un candado más viejo que esto es de una corrida que terminó mal.
STALE_LOCK_HOURS = 14

_DEFAULT_CER = str(Paths.CERTIFICATES / "firma.cer")
_DEFAULT_KEY = str(Paths.CERTIFICATES / "firma.key")


def _workspace() -> Workspace:
    """Se arma en cada llamada para respetar las rutas de este módulo."""

    return Workspace(
        database_file=Paths.DATABASE_FILE,
        config_file=Paths.CONFIG_FILE,
        credentials_file=CREDENTIALS_FILE,
        lock_file=LOCK_FILE,
        log_file=LOG_FILE,
        packages_dir=PACKAGES_FOLDER,
        default_cfdi_dir=DEFAULT_FOLDER,
    )


def _Lock():
    return _workspace().lock()


# Nunca esperar más de esto entre dos consultas al SAT.
MAX_SLEEP_SECONDS = 60 * 60

# Si la ventana está usando el SAT, se espera un poco y se vuelve a intentar.
BUSY_SLEEP_SECONDS = 30
BUSY_ATTEMPTS = 40


@contextmanager
def _turn():
    """El turno para usar el SAT, esperando si lo tiene la ventana."""

    for attempt in range(BUSY_ATTEMPTS):
        lock = _Lock()
        try:
            lock.__enter__()
            break
        except BusyError:
            if attempt == BUSY_ATTEMPTS - 1:
                raise
            clock.sleep(BUSY_SLEEP_SECONDS)
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def _read_config() -> dict:
    return _workspace().read_config()


def _write_config(config: dict) -> None:
    _workspace().write_config(config)


def _credentials():
    return _workspace().credentials()


def _fiel(args: argparse.Namespace):
    """
    Usa la e.firma guardada si existe (sin pedir contraseña); si no, la
    pide como siempre.
    """

    saved = _credentials().list()
    explicit = args.cer != _DEFAULT_CER or args.key != _DEFAULT_KEY

    if saved and not explicit:
        if args.rfc:
            rfc = args.rfc.upper()
        elif len(saved) == 1:
            rfc = saved[0].rfc
        else:
            raise ValueError(
                "Hay varias e.firmas guardadas; indique cuál con --rfc "
                + ", ".join(item.rfc for item in saved)
            )

        fiel = _credentials().load(rfc)
        print(f"e.firma de : {fiel.name} ({fiel.rfc}), guardada")
        return fiel

    return _load_fiel(args)


def cfdi_folder() -> Path:
    return _workspace().cfdi_folder


def _open_store() -> DownloadStore:
    return _workspace().open_store()


def _flow(args: argparse.Namespace, store: DownloadStore, fiel=None) -> DownloadFlow:
    return _workspace().flow(store, fiel or _fiel(args))


# ----------------------------------------------------------------------
# Comandos
# ----------------------------------------------------------------------


def cmd_carpeta(args: argparse.Namespace) -> None:
    if args.ruta:
        folder = _clean_path(args.ruta)
        folder.mkdir(parents=True, exist_ok=True)

        config = _read_config()
        config[CONFIG_KEY] = str(folder)
        _write_config(config)

    print(f"Los XML se guardan en: {cfdi_folder()}")


def cmd_solicitar(args: argparse.Namespace) -> None:
    start_day = args.desde or (date.today() - timedelta(days=1))
    end_day = args.hasta or start_day

    direction = DownloadDirection.ISSUED if args.emitidos else DownloadDirection.RECEIVED
    request_type = RequestType.METADATA if args.metadata else RequestType.XML

    with _open_store() as store:
        flow = _flow(args, store)

        parameters = DownloadParameters(
            rfc=flow.gateway.rfc,
            start=datetime.combine(start_day, time(0, 0, 0)),
            end=datetime.combine(end_day, time(23, 59, 59)),
            direction=direction,
            request_type=request_type,
        )

        print(
            f"\nSolicitud  : {direction.value.capitalize()}, "
            f"{'Metadata' if args.metadata else 'XML'}, "
            f"del {start_day:%d/%m/%Y} al {end_day:%d/%m/%Y}"
        )

        stored = flow.request(parameters, confirm_last_attempt=args.confirmar)

        print(f"Aceptada   : {stored.request_id}")
        print(f"Se verifica: {stored.next_check_at:%H:%M}")

        if args.esperar:
            _wait(flow)
        else:
            print("\nPara que verifique y descargue sola:")
            print("  python scripts/descarga.py procesar --esperar")


def cmd_procesar(args: argparse.Namespace) -> None:
    with _open_store() as store:
        if not store.open_requests():
            print("No hay solicitudes pendientes.")
            return

        flow = _flow(args, store)

        if args.esperar:
            _wait(flow)
        else:
            with _Lock():
                _run_once(flow)
                _print_next(flow)


def cmd_estado(args: argparse.Namespace) -> None:
    with _open_store() as store:
        requests = store.list_requests()

        if not requests:
            print("No hay solicitudes registradas.")
            return

        print(f"Carpeta de XML: {cfdi_folder()}")
        print(f"CFDI guardados: {store.count_cfdi()}\n")

        for item in requests:
            print(
                f"{item.created_at:%d/%m/%Y %H:%M}  "
                f"{item.direction.value.capitalize():<9} "
                f"{'XML' if item.request_type is RequestType.XML else 'Metadata':<8} "
                f"{item.start_at:%d/%m/%Y}-{item.end_at:%d/%m/%Y}  "
                f"{item.state.label:<21} CFDI {item.cfdi_count:>5}"
            )
            print(f"    {item.request_id}  {item.sat_message}")

            if item.state.is_open and item.next_check_at:
                print(f"    Siguiente consulta: {item.next_check_at:%d/%m/%Y %H:%M}")


def cmd_excel_pagos(args: argparse.Namespace) -> None:
    folder = _clean_path(args.carpeta) if args.carpeta else cfdi_folder()

    if not folder.is_dir():
        raise ValueError(f"No existe la carpeta: {folder}")

    if args.salida:
        output = _clean_path(args.salida)
        if output.suffix.lower() != ".xlsx":
            output = output / f"Complementos_Pago_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    else:
        output = (
            cfdi_folder() / "Reportes"
            / f"Complementos_Pago_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
        )

    print(f"Leyendo XML de: {folder}")

    def progress(number: int, total: int) -> None:
        if number == total or number % 500 == 0:
            print(f"  {number} de {total} XML")

    if args.emitidos:
        result = issued_payments_excel.collect_issued_payments(folder, args.desde, args.hasta, progress)
        issued_payments_excel.write_excel(result, output)
    else:
        result = collect_payments(folder, args.desde, args.hasta, progress)
        write_excel(result, output)

    print(f"\nXML leídos              : {result.xml_count}")
    print(f"Complementos de pago    : {result.payment_files}")
    if result.repeated:
        print(f"Repetidos (no se cuentan): {result.repeated}")
    if result.skipped_by_date:
        print(f"Fuera del periodo       : {result.skipped_by_date}")
    print(f"Renglones (facturas)    : {len(result.rows)}")
    print(f"XML con error           : {len(result.errors)}")
    print(f"\nExcel: {output}")


def _company_rfc(args: argparse.Namespace) -> str:
    if args.rfc:
        return args.rfc.strip().upper()

    saved = _credentials().list()
    if len(saved) == 1:
        return saved[0].rfc

    settings = _schedule_settings()
    if settings is not None and len(settings.rfcs) == 1:
        return settings.rfcs[0]

    raise ValueError("Indique la empresa con --rfc (por ejemplo --rfc CLA240930JS9).")


def cmd_excel_retenciones(args: argparse.Namespace) -> None:
    rfc = _company_rfc(args)
    folder = _clean_path(args.carpeta) if args.carpeta else cfdi_folder()

    if not folder.is_dir():
        raise ValueError(f"No existe la carpeta: {folder}")

    name = f"Retenciones_{rfc}_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    if args.salida:
        output = _clean_path(args.salida)
        if output.suffix.lower() != ".xlsx":
            output = output / name
    else:
        output = cfdi_folder() / "Reportes" / name

    print(f"Empresa: {rfc}")
    print(f"Leyendo XML de: {folder}")

    def progress(number: int, total: int) -> None:
        if number == total or number % 1000 == 0:
            print(f"  {number * 100 // total}%")

    result = withholdings_excel.collect_withholdings(
        folder, rfc, args.desde, args.hasta, progress
    )
    withholdings_excel.write_excel(result, output)

    for side in (withholdings_excel.RECEIVED, withholdings_excel.ISSUED):
        invoices = [r for r in result.invoices if r.side == side]
        ppd_open = sum(1 for r in invoices if r.ppd_status == "Sin complemento de pago")
        print(f"\n{side}: {withholdings_excel.SIDE_TITLE[side]}")
        print(f"  Facturas con retención : {len(invoices)}")
        print(f"    PUE / PPD            : {sum(r.method != 'PPD' for r in invoices)} / {sum(r.method == 'PPD' for r in invoices)}")
        print(f"    PPD sin pago         : {ppd_open}")
        print(f"  Pagos con retención    : {sum(1 for r in result.payments if r.side == side)}")

    print(f"\nXML leídos: {result.xml_count}   con error: {len(result.errors)}")
    print(f"Excel: {output}")


def cmd_guardar_efirma(args: argparse.Namespace) -> None:
    cer, key = _clean_path(args.cer), _clean_path(args.key)

    for label, path in (("certificado (.cer)", cer), ("llave (.key)", key)):
        if not path.is_file():
            raise FielError(f"No existe el archivo de {label}: {path}")

    password = getpass.getpass("Contraseña de la llave privada (no se muestra): ")
    saved = _credentials().save(cer, key, password)

    print(f"\ne.firma guardada: {saved.name} ({saved.rfc})")
    print(f"Vigente hasta   : {saved.valid_until}")
    print(
        "La contraseña quedó protegida con su usuario de Windows; solo esta "
        "cuenta, en esta computadora, puede usarla."
    )


def cmd_efirmas(args: argparse.Namespace) -> None:
    store = _credentials()

    if args.quitar:
        if store.remove(args.quitar):
            print(f"Se quitó la e.firma de {args.quitar.upper()}.")
        else:
            print(f"No había e.firma guardada de {args.quitar.upper()}.")
        return

    saved = store.list()
    if not saved:
        print("No hay e.firmas guardadas.")
        return

    for item in saved:
        print(f"{item.rfc}  {item.name}  vigente hasta {item.valid_until}")


def _schedule_settings() -> ScheduleSettings | None:
    return _workspace().schedule_settings()


def _powershell(command: str) -> None:
    scheduled_task.run_powershell(command)


def cmd_programar(args: argparse.Namespace) -> None:
    saved = {item.rfc: item for item in _credentials().list()}

    if not saved:
        raise ValueError(
            "Primero guarde la e.firma: python scripts/descarga.py guardar-efirma"
        )

    if args.empresas:
        rfcs = [rfc.strip().upper() for rfc in args.empresas.split(",") if rfc.strip()]
    elif args.rfc:
        rfcs = [args.rfc.strip().upper()]
    else:
        rfcs = sorted(saved)

    missing = [rfc for rfc in rfcs if rfc not in saved]
    if missing:
        raise ValueError(f"No hay e.firma guardada de: {', '.join(missing)}.")

    settings = ScheduleSettings(
        rfcs=rfcs,
        hour=args.hora,
        lookback_days=args.dias,
        sweep_day=args.dia_repaso,
    )
    settings.validate()

    config = _read_config()
    config[SCHEDULE_KEY] = settings.to_dict()
    _write_config(config)

    _powershell(scheduled_task.task_script(settings.hour))

    print(f"Descarga programada de lunes a sábado a las {settings.hour}.")
    for rfc in rfcs:
        print(f"  Empresa    : {rfc}  {saved[rfc].name}")
    print(f"  Diario     : los últimos {settings.lookback_days} días (hasta ayer)")
    print(f"  Repaso     : desde el día {settings.sweep_day}, el mes anterior completo")
    print("  Qué baja   : XML Recibidos")
    print(f"  Carpeta    : {cfdi_folder()}")
    print(f"  Bitácora   : {LOG_FILE}")
    print(
        "Si la computadora está apagada a esa hora, corre en cuanto se encienda "
        "con su sesión iniciada."
    )


def cmd_desprogramar(args: argparse.Namespace) -> None:
    _powershell(
        f"Unregister-ScheduledTask -TaskName {scheduled_task.ps_quote(TASK_NAME)} -Confirm:$false"
    )

    config = _read_config()
    config.pop(SCHEDULE_KEY, None)
    _write_config(config)

    print("Se quitó la descarga programada. La e.firma guardada sigue ahí.")


class _Tee(io.TextIOBase):
    """Escribe en pantalla (si hay) y en la bitácora."""

    def __init__(self, screen, log) -> None:
        self._screen = screen
        self._log = log

    def write(self, text: str) -> int:
        if self._screen is not None:
            try:
                self._screen.write(text)
            except (OSError, ValueError):
                pass
        self._log.write(text)
        self._log.flush()
        return len(text)

    def flush(self) -> None:
        if self._screen is not None:
            try:
                self._screen.flush()
            except (OSError, ValueError):
                pass


def cmd_programada(args: argparse.Namespace) -> None:
    """La corrida diaria: la lanza el Programador de tareas de Windows."""

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

    with open(LOG_FILE, "a", encoding="utf-8") as log:
        tee = _Tee(sys.stdout, log)
        with redirect_stdout(tee), redirect_stderr(_Tee(sys.stderr, log)):
            print(f"\n===== Descarga programada {datetime.now():%d/%m/%Y %H:%M} =====")
            try:
                _scheduled_run(date.today())
            except Exception as error:  # la bitácora debe registrar cualquier falla
                print(f"ERROR: {error}")
                raise


def _scheduled_run(today: date) -> None:
    if not runs_on(today):
        print("Hoy es domingo: no se descarga. Lo del sábado y el domingo se baja el lunes.")
        return

    settings = _schedule_settings()

    if settings is None:
        raise ValueError(
            "No hay descarga programada configurada: use "
            "python scripts/descarga.py programar"
        )

    with _open_store() as store:
        flows = []
        runs: dict[str, dict] = {}

        with _turn():
            for rfc in settings.rfcs:
                print(f"\n== {rfc} ==")
                run = {"id": store.start_scheduled_run(rfc, datetime.now()), "requested": 0,
                       "skipped": 0, "problems": []}
                runs[rfc] = run
                try:
                    fiel = _credentials().load(rfc)
                except (CredentialError, FielError) as error:
                    print(f"No se puede usar la e.firma de {rfc}: {error}")
                    store.finish_scheduled_run(
                        run["id"], "Falló", f"No se pudo usar la e.firma: {error}"
                    )
                    del runs[rfc]
                    continue

                days_left = (fiel.valid_until.date() - today).days
                if days_left <= 30:
                    print(f"AVISO: la e.firma de {fiel.rfc} vence en {days_left} días.")
                    run["problems"].append(f"La e.firma vence en {days_left} días")

                flow = _flow(args=None, store=store, fiel=fiel)
                flows.append(flow)

                last_end = {
                    (direction, kind): store.latest_end(
                        rfc, DownloadDirection(direction), RequestType(kind)
                    )
                    for direction, kind in settings.kinds
                }

                try:
                    for planned in plan(settings, rfc, today, last_end):
                        left = flow.uses_left(planned.parameters)
                        if left == 0:
                            print(f"{planned.reason}: agotado en el SAT, se omite.")
                            run["skipped"] += 1
                            continue
                        if left < 2:
                            print(f"{planned.reason}: ya se había pedido, se omite.")
                            run["skipped"] += 1
                            continue

                        try:
                            stored = flow.request(planned.parameters)
                        except SatRejectedError as error:
                            print(f"{planned.reason}: {error}")
                            run["problems"].append(f"{planned.reason}: {error}")
                            continue

                        run["requested"] += 1
                        print(f"{planned.reason}: aceptada ({stored.request_id}).")
                except (SatAuthenticationError, SatRejectedError, SatServiceError) as error:
                    # Lo pedido queda registrado; las demás empresas siguen.
                    print(f"Error con el SAT para {rfc}: {error}")
                    run["problems"].append(f"Error con el SAT: {error}")

        if not flows:
            raise ValueError("Ninguna empresa de la descarga programada tiene e.firma utilizable.")

        deadline = datetime.combine(today, time(SCHEDULED_DEADLINE_HOUR, 0))
        failure = ""
        since = clock.time() - 1
        try:
            _wait(flows, until=deadline, quiet=True)
        except Exception as error:
            failure = str(error) or error.__class__.__name__
            raise
        finally:
            for rfc, run in runs.items():
                pending = sum(1 for item in store.open_requests() if item.rfc == rfc)
                problems = list(run["problems"])
                if pending:
                    problems.append(f"{pending} solicitud(es) siguen en el SAT; se terminan después")
                if failure:
                    problems.append(failure)
                result = "Falló" if failure else ("Con avisos" if problems else "Completa")
                store.finish_scheduled_run(
                    run["id"], result, "; ".join(problems),
                    requested=run["requested"], skipped=run["skipped"],
                )
            for rfc in runs:
                _validate(rfc, since)
            _publish()


def _publish() -> None:
    """Actualiza lo que consultan los equipos de pólizas, si se comparte."""

    try:
        problems = consultation.publish(_workspace())
    except Exception as error:  # noqa: BLE001 - se anota en la bitácora
        problems = [str(error)]
    for problem in problems:
        print(f"Consulta de pólizas, no se copió {problem}")


def _validate(rfc: str, since: float) -> None:
    """Valida los XML recibidos en la corrida; si falla, la descarga ya quedó guardada."""

    try:
        text, _ = xml_service.news(_workspace(), rfc, since)
        if text:
            print(f"{rfc}: {text}")
    except Exception as error:  # noqa: BLE001 - se anota en la bitácora
        print(f"{rfc}: los XML se guardaron, pero no se pudieron validar: {error}")


# ----------------------------------------------------------------------


def _run_once(flow: DownloadFlow) -> None:
    for report in flow.process_due():
        stamp = datetime.now().strftime("%H:%M")
        line = f"[{stamp}] {report.request_id}: {report.state.label}"

        if report.new_cfdis:
            line += f", {report.new_cfdis} XML nuevos"

        print(line)

        if report.message and report.state is not SatRequestState.DOWNLOADED:
            print(f"         {report.message}")

        if report.state is SatRequestState.DOWNLOADED:
            print(f"         Guardados en {cfdi_folder()}")


def _flows(flow) -> list[DownloadFlow]:
    return flow if isinstance(flow, list) else [flow]


def _next_due(flows: list[DownloadFlow]) -> datetime | None:
    times = [moment for moment in (flow.next_due_at() for flow in flows) if moment]
    return min(times) if times else None


def _print_next(flow: DownloadFlow) -> None:
    next_at = _next_due(_flows(flow))
    if next_at:
        print(f"\nSiguiente consulta: {next_at:%d/%m/%Y %H:%M}")


def _wait(flow, until: datetime | None = None, quiet: bool = False) -> None:
    """
    Verifica hasta terminar; acepta un flujo o una lista (una por empresa).

    Solo ocupa el turno mientras consulta. Una solicitud detenida en el SAT
    puede esperar horas, y con el turno ocupado la ventana no podía pedir nada.
    """

    flows = _flows(flow)

    if quiet:
        print("\nVerificando con el SAT.")
    else:
        print("\nVerificando con el SAT. Puede cerrar con Ctrl+C; lo pendiente queda registrado.")

    try:
        while True:
            try:
                with _Lock():
                    for current in flows:
                        try:
                            _run_once(current)
                        except (SatAuthenticationError, SatRejectedError, SatServiceError) as error:
                            if len(flows) == 1:
                                raise
                            # Con varias empresas, la falla de una no detiene a las demás.
                            print(f"Error con el SAT para {current.gateway.rfc}: {error}")
            except BusyError:
                # La ventana está usando el SAT.
                if until is not None and datetime.now() > until:
                    return
                clock.sleep(BUSY_SLEEP_SECONDS)
                continue

            next_at = _next_due(flows)

            if next_at is None:
                print("\nTerminado: no quedan solicitudes pendientes.")
                return

            if until is not None and next_at > until:
                print(
                    f"\nSe deja de esperar a las {until:%H:%M}; lo pendiente "
                    "se retoma en la siguiente corrida."
                )
                return

            seconds = (next_at - datetime.now()).total_seconds()
            seconds = min(max(seconds, 1), MAX_SLEEP_SECONDS)
            print(f"         Siguiente consulta a las {datetime.now() + timedelta(seconds=seconds):%H:%M}")
            clock.sleep(seconds)

    except KeyboardInterrupt:
        print("\nDetenido. Continúe después con: python scripts/descarga.py procesar --esperar")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="descarga",
        description="Descarga masiva del SAT con registro y carpetas ordenadas.",
    )
    parser.add_argument(
        "--cer",
        default=_DEFAULT_CER,
        help="Archivo .cer de la e.firma (por defecto certificados\\firma.cer)",
    )
    parser.add_argument(
        "--key",
        default=_DEFAULT_KEY,
        help="Archivo .key de la e.firma (por defecto certificados\\firma.key)",
    )
    parser.add_argument("--rfc", help="Empresa a usar si hay varias e.firmas guardadas")

    commands = parser.add_subparsers(dest="command", required=True)

    folder = commands.add_parser("carpeta", help="Ver o cambiar dónde se guardan los XML")
    folder.add_argument("ruta", nargs="?")

    request = commands.add_parser("solicitar", help="Pedir XML (o Metadata) al SAT")
    request.add_argument("--desde", type=_date, help="dd/mm/aaaa (por defecto ayer)")
    request.add_argument("--hasta", type=_date, help="dd/mm/aaaa (por defecto = desde)")
    request.add_argument("--emitidos", action="store_true", help="Emitidos (por defecto recibidos)")
    request.add_argument("--metadata", action="store_true", help="Metadata (por defecto XML)")
    request.add_argument(
        "--confirmar",
        action="store_true",
        help="Usar la última oportunidad con los mismos datos",
    )
    request.add_argument("--esperar", action="store_true", help="Quedarse verificando hasta descargar")

    process = commands.add_parser("procesar", help="Verificar y descargar lo pendiente")
    process.add_argument("--esperar", action="store_true", help="Quedarse hasta terminar")

    commands.add_parser("estado", help="Ver las solicitudes registradas")

    withholdings = commands.add_parser(
        "excel-retenciones",
        help="Excel de retenciones (IVA/ISR) por PUE/PPD, emitidos y recibidos",
    )
    withholdings.add_argument("--carpeta", help="Carpeta con XML (por defecto la de descargas)")
    withholdings.add_argument("--salida", help="Archivo .xlsx o carpeta donde dejarlo")
    withholdings.add_argument("--desde", type=_date, help="Mes de la retención desde dd/mm/aaaa")
    withholdings.add_argument("--hasta", type=_date, help="Mes de la retención hasta dd/mm/aaaa")

    commands.add_parser(
        "guardar-efirma",
        help="Guardar la e.firma (contraseña protegida con Windows) para descargas programadas",
    )

    fiels = commands.add_parser("efirmas", help="Ver o quitar e.firmas guardadas")
    fiels.add_argument("--quitar", metavar="RFC", help="Quitar la e.firma de ese RFC")

    schedule = commands.add_parser("programar", help="Programar la descarga diaria")
    schedule.add_argument("--hora", default="09:00", help="HH:MM (por defecto 09:00)")
    schedule.add_argument(
        "--empresas",
        help="RFC separados por coma (por defecto todas las e.firmas guardadas)",
    )
    schedule.add_argument("--dias", type=int, default=3, help="Días hacia atrás (por defecto 3)")
    schedule.add_argument(
        "--dia-repaso", type=int, default=5,
        help="Desde qué día del mes repasar el mes anterior (por defecto 5)",
    )

    commands.add_parser("desprogramar", help="Quitar la descarga diaria")
    commands.add_parser("programada", help="(La usa Windows) corrida diaria")

    payments = commands.add_parser(
        "excel-pagos", help="Excel de complementos de pago a partir de los XML"
    )
    payments.add_argument(
        "--carpeta", help="Carpeta con XML (por defecto la de descargas, con subcarpetas)"
    )
    payments.add_argument("--salida", help="Archivo .xlsx o carpeta donde dejarlo")
    payments.add_argument("--desde", type=_date, help="Fecha de emisión desde dd/mm/aaaa")
    payments.add_argument("--hasta", type=_date, help="Fecha de emisión hasta dd/mm/aaaa")
    payments.add_argument(
        "--emitidos",
        action="store_true",
        help="Estructura de emitidos: con desglose de IVA y retenciones por factura",
    )

    return parser


COMMANDS = {
    "carpeta": cmd_carpeta,
    "solicitar": cmd_solicitar,
    "procesar": cmd_procesar,
    "estado": cmd_estado,
    "excel-pagos": cmd_excel_pagos,
    "excel-retenciones": cmd_excel_retenciones,
    "guardar-efirma": cmd_guardar_efirma,
    "efirmas": cmd_efirmas,
    "programar": cmd_programar,
    "desprogramar": cmd_desprogramar,
    "programada": cmd_programada,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        COMMANDS[args.command](args)
    except LastAttemptWarning as warning:
        print(f"\nATENCIÓN: {warning}", file=sys.stderr)
        print("Si está seguro, repita el comando agregando --confirmar.", file=sys.stderr)
        return 2
    except (
        FielError,
        RequestLimitError,
        SatAuthenticationError,
        SatRejectedError,
        SatServiceError,
        CredentialError,
        BusyError,
        scheduled_task.TaskError,
        ValueError,
    ) as error:
        print(f"\nERROR: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

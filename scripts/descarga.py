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
import json
import os
import subprocess
import sys
import time as clock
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
from reports.payments_excel import collect_payments, write_excel  # noqa: E402
from sat.credential_store import CredentialError, CredentialStore  # noqa: E402
from sat.request_manager import DownloadParameters  # noqa: E402
from sat.schedule import ScheduleSettings, plan  # noqa: E402
from sat.sat_gateway import SatAuthenticationError, SatGateway  # noqa: E402
from sat.soap_client import SatServiceError  # noqa: E402
from sat.xml_organizer import XmlOrganizer  # noqa: E402
from shared.paths import Paths  # noqa: E402

DEFAULT_FOLDER = Paths.DOWNLOADS / "DescargaMasiva"
PACKAGES_FOLDER = Paths.DOWNLOADS / "paquetes"
CREDENTIALS_FILE = Paths.DATA / "efirmas.json"
LOCK_FILE = Paths.DATA / "descarga.lock"
LOG_FILE = Paths.LOGS / "descarga_programada.log"
CONFIG_KEY = "carpeta_cfdi"
SCHEDULE_KEY = "programacion"
TASK_NAME = "SATDownloaderPro - Descarga diaria"

# La corrida programada deja de esperar al SAT a esta hora; lo pendiente
# se retoma en la corrida del día siguiente.
SCHEDULED_DEADLINE_HOUR = 21

# Un candado más viejo que esto es de una corrida que terminó mal.
STALE_LOCK_HOURS = 14

_DEFAULT_CER = str(Paths.CERTIFICATES / "firma.cer")
_DEFAULT_KEY = str(Paths.CERTIFICATES / "firma.key")


class _Lock:
    """Evita que dos corridas atiendan las mismas solicitudes a la vez."""

    def __enter__(self) -> "_Lock":
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)

        if LOCK_FILE.exists():
            age = datetime.now() - datetime.fromtimestamp(LOCK_FILE.stat().st_mtime)
            if age < timedelta(hours=STALE_LOCK_HOURS):
                raise ValueError(
                    "Ya hay otra descarga trabajando; espere a que termine."
                )
            LOCK_FILE.unlink(missing_ok=True)

        try:
            handle = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as error:
            raise ValueError("Ya hay otra descarga trabajando; espere a que termine.") from error

        os.write(handle, str(os.getpid()).encode("ascii"))
        os.close(handle)
        return self

    def __exit__(self, *exc) -> None:
        LOCK_FILE.unlink(missing_ok=True)

# Nunca esperar más de esto entre dos consultas al SAT.
MAX_SLEEP_SECONDS = 60 * 60


def _read_config() -> dict:
    try:
        return json.loads(Paths.CONFIG_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _write_config(config: dict) -> None:
    Paths.CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    Paths.CONFIG_FILE.write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _credentials() -> CredentialStore:
    return CredentialStore(CREDENTIALS_FILE)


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
    value = _read_config().get(CONFIG_KEY)
    return Path(value) if value else DEFAULT_FOLDER


def _open_store() -> DownloadStore:
    return DownloadStore(Paths.DATABASE_FILE)


def _flow(args: argparse.Namespace, store: DownloadStore, fiel=None) -> DownloadFlow:
    fiel = fiel or _fiel(args)
    return DownloadFlow(
        gateway=SatGateway(fiel),
        store=store,
        organizer=XmlOrganizer(cfdi_folder()),
        packages_dir=PACKAGES_FOLDER,
    )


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

        with _Lock():
            if args.esperar:
                _wait(flow)
            else:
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

    result = collect_payments(folder, args.desde, args.hasta, progress)
    write_excel(result, output)

    print(f"\nXML leídos              : {result.xml_count}")
    print(f"Complementos de pago    : {result.payment_files}")
    if result.skipped_by_date:
        print(f"Fuera del periodo       : {result.skipped_by_date}")
    print(f"Renglones (facturas)    : {len(result.rows)}")
    print(f"XML con error           : {len(result.errors)}")
    print(f"\nExcel: {output}")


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


def _print_next(flow: DownloadFlow) -> None:
    next_at = flow.next_due_at()
    if next_at:
        print(f"\nSiguiente consulta: {next_at:%d/%m/%Y %H:%M}")


def _wait(flow: DownloadFlow, until: datetime | None = None) -> None:
    print("\nVerificando con el SAT. Puede cerrar con Ctrl+C; lo pendiente queda registrado.")

    try:
        while True:
            _run_once(flow)
            next_at = flow.next_due_at()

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

    payments = commands.add_parser(
        "excel-pagos", help="Excel de complementos de pago a partir de los XML"
    )
    payments.add_argument(
        "--carpeta", help="Carpeta con XML (por defecto la de descargas, con subcarpetas)"
    )
    payments.add_argument("--salida", help="Archivo .xlsx o carpeta donde dejarlo")
    payments.add_argument("--desde", type=_date, help="Fecha de emisión desde dd/mm/aaaa")
    payments.add_argument("--hasta", type=_date, help="Fecha de emisión hasta dd/mm/aaaa")

    return parser


COMMANDS = {
    "carpeta": cmd_carpeta,
    "solicitar": cmd_solicitar,
    "procesar": cmd_procesar,
    "estado": cmd_estado,
    "excel-pagos": cmd_excel_pagos,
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
        ValueError,
    ) as error:
        print(f"\nERROR: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

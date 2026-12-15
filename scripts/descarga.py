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
import json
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
from sat.request_manager import DownloadParameters  # noqa: E402
from sat.sat_gateway import SatAuthenticationError, SatGateway  # noqa: E402
from sat.soap_client import SatServiceError  # noqa: E402
from sat.xml_organizer import XmlOrganizer  # noqa: E402
from shared.paths import Paths  # noqa: E402

DEFAULT_FOLDER = Paths.DOWNLOADS / "DescargaMasiva"
PACKAGES_FOLDER = Paths.DOWNLOADS / "paquetes"
CONFIG_KEY = "carpeta_cfdi"

# Nunca esperar más de esto entre dos consultas al SAT.
MAX_SLEEP_SECONDS = 60 * 60


def _read_config() -> dict:
    try:
        return json.loads(Paths.CONFIG_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def cfdi_folder() -> Path:
    value = _read_config().get(CONFIG_KEY)
    return Path(value) if value else DEFAULT_FOLDER


def _open_store() -> DownloadStore:
    return DownloadStore(Paths.DATABASE_FILE)


def _flow(args: argparse.Namespace, store: DownloadStore) -> DownloadFlow:
    fiel = _load_fiel(args)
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
        Paths.CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        Paths.CONFIG_FILE.write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
        )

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


def _wait(flow: DownloadFlow) -> None:
    print("\nVerificando con el SAT. Puede cerrar con Ctrl+C; lo pendiente queda registrado.")

    try:
        while True:
            _run_once(flow)
            next_at = flow.next_due_at()

            if next_at is None:
                print("\nTerminado: no quedan solicitudes pendientes.")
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
        default=str(Paths.CERTIFICATES / "firma.cer"),
        help="Archivo .cer de la e.firma (por defecto certificados\\firma.cer)",
    )
    parser.add_argument(
        "--key",
        default=str(Paths.CERTIFICATES / "firma.key"),
        help="Archivo .key de la e.firma (por defecto certificados\\firma.key)",
    )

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

    return parser


COMMANDS = {
    "carpeta": cmd_carpeta,
    "solicitar": cmd_solicitar,
    "procesar": cmd_procesar,
    "estado": cmd_estado,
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
        ValueError,
    ) as error:
        print(f"\nERROR: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

"""
===============================================================================
SAT Downloader Pro
Archivo    : scripts/prueba_sat.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Prueba manual contra el web service REAL del SAT con tu e.firma.

    Pasos (cada uno se corre por separado; la verificación puede tardar
    de minutos a horas):

      1. autenticar   Solo obtiene el token. No consume solicitudes.
      2. solicitar    Pide un periodo (por defecto: ayer, recibidos, Metadata).
      3. verificar    Consulta el estado con el IdSolicitud del paso 2.
      4. descargar    Baja un paquete con el IdPaquete del paso 3.

    Ejemplo (desde la carpeta del proyecto):

      python scripts/prueba_sat.py --cer C:\\ruta\\firma.cer --key C:\\ruta\\firma.key autenticar

    La contraseña se pide en la terminal y no se muestra ni se guarda.
    Las respuestas del SAT (sin el token) y los paquetes se guardan en
    downloads/prueba_sat/, que git ignora.

    Cuidado: el SAT solo permite pedir 2 veces de por vida el mismo periodo
    con los mismos parámetros. Use periodos cortos para probar.
===============================================================================
"""

from __future__ import annotations

import argparse
import getpass
import re
import sys
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from models.enums import DownloadDirection, RequestType  # noqa: E402
from sat.authentication_service import AuthenticationService  # noqa: E402
from sat.download_service import SatDownloadService  # noqa: E402
from sat.fiel import Fiel, FielError  # noqa: E402
from sat.request_manager import DownloadParameters  # noqa: E402
from sat.request_service import SatRequestService  # noqa: E402
from sat.soap_client import SatServiceError  # noqa: E402
from sat.verify_service import SatVerifyService  # noqa: E402

OUTPUT = ROOT / "downloads" / "prueba_sat"


def _save(name: str, content: str) -> Path:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = OUTPUT / f"{stamp}-{name}.xml"
    path.write_text(content, encoding="utf-8")
    return path


def _clean_path(value: str) -> Path:
    """Quita espacios y comillas sobrantes al copiar y pegar rutas."""

    return Path(value.strip().strip('"').strip("'").strip())


def _load_fiel(args: argparse.Namespace) -> Fiel:
    args.cer = _clean_path(args.cer)
    args.key = _clean_path(args.key)

    for label, path in (("certificado (.cer)", args.cer), ("llave (.key)", args.key)):
        if not path.is_file():
            raise FielError(f"No existe el archivo de {label}: {path}")

    password = getpass.getpass(
        "Contraseña de la llave privada (no se muestra): "
    )

    fiel = Fiel.from_files(args.cer, args.key, password)

    print(f"e.firma de : {fiel.name}")
    print(f"RFC        : {fiel.rfc}")
    print(
        "Vigencia   : "
        f"{fiel.valid_from:%d/%m/%Y} al {fiel.valid_until:%d/%m/%Y}"
    )

    if not fiel.is_current():
        raise FielError("La e.firma no está vigente.")

    return fiel


def _authenticate(fiel: Fiel) -> str:
    service = AuthenticationService()
    service.configure(fiel)

    print("\nAutenticando con el SAT...")
    result = service.authenticate()

    if not result.success:
        raise RuntimeError(f"El SAT rechazó la autenticación: {result.message}")

    print("Autenticación correcta (token válido 5 minutos).")
    return result.token


def cmd_autenticar(fiel: Fiel, args: argparse.Namespace) -> None:
    _authenticate(fiel)


def cmd_solicitar(fiel: Fiel, args: argparse.Namespace) -> None:
    start_day = args.desde or (date.today() - timedelta(days=1))
    end_day = args.hasta or start_day

    parameters = DownloadParameters(
        rfc=fiel.rfc,
        start=datetime.combine(start_day, time(0, 0, 0)),
        end=datetime.combine(end_day, time(23, 59, 59)),
        direction=(
            DownloadDirection.ISSUED if args.emitidos else DownloadDirection.RECEIVED
        ),
        request_type=RequestType.XML if args.xml else RequestType.METADATA,
    )

    print(
        f"\nSolicitud: {parameters.direction.value.lower()}, "
        f"{'XML' if args.xml else 'Metadata'}, "
        f"del {start_day:%d/%m/%Y} al {end_day:%d/%m/%Y}"
    )

    token = _authenticate(fiel)

    service = SatRequestService()
    service.configure(fiel)

    response = service.send_request(parameters, token)
    saved = _save("solicitud", response)
    result = service.parse_response(response)

    print(f"Código     : {result.status_code}")
    print(f"Mensaje    : {result.message}")
    print(f"Respuesta  : {saved}")

    if result.success:
        print(f"\nIdSolicitud: {result.request_id}")
        print("Siguiente paso (espere unos minutos):")
        print(f"  python scripts/prueba_sat.py --cer ... --key ... verificar {result.request_id}")


_ID_PATTERN = re.compile(
    r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(_\d+)?$"
)


def _clean_id(value: str, label: str) -> str:
    """Quita espacios y caracteres invisibles; valida el formato del SAT."""

    cleaned = "".join(
        char for char in value if char.isascii() and not char.isspace()
    )

    if not _ID_PATTERN.match(cleaned):
        raise ValueError(
            f"{label} con formato inválido: {cleaned!r}. "
            "Cópielo de la salida del paso anterior."
        )

    if cleaned != value:
        print(f"Aviso      : se limpiaron caracteres de más en el {label}.")

    print(f"{label:<11}: {cleaned}")
    return cleaned


def cmd_verificar(fiel: Fiel, args: argparse.Namespace) -> None:
    args.id_solicitud = _clean_id(args.id_solicitud, "IdSolicitud")
    token = _authenticate(fiel)

    service = SatVerifyService()
    service.configure(fiel)

    response = service.send_request(args.id_solicitud, token)
    saved = _save("verificacion", response)
    result = service.parse_response(response)

    print(f"Código     : {result.status_code} {result.message}")

    if not result.success:
        print(f"Respuesta  : {saved}")
        print(
            "\nEl SAT no pudo consultar la solicitud (error de su lado). "
            "Suele ser temporal: vuelva a verificar en unos minutos con el "
            "mismo IdSolicitud. La solicitud no se pierde."
        )
        return

    print(f"Estado     : {result.status_text}")
    print(f"CFDI       : {result.number_of_cfdis}")
    print(f"Respuesta  : {saved}")

    if result.is_in_progress:
        print("\nTodavía no termina. Vuelva a verificar más tarde.")

    if result.is_finished:
        print("\nPaquetes:")
        for package_id in result.packages:
            print(f"  {package_id}")
        print("Siguiente paso:")
        print("  python scripts/prueba_sat.py --cer ... --key ... descargar <IdPaquete>")


def cmd_descargar(fiel: Fiel, args: argparse.Namespace) -> None:
    args.id_paquete = _clean_id(args.id_paquete, "IdPaquete")
    token = _authenticate(fiel)

    service = SatDownloadService()
    service.configure(fiel)

    response = service.send_request(args.id_paquete, token)
    result = service.parse_response(response, args.id_paquete)

    print(f"Código     : {result.status_code} {result.message}")

    if not result.success:
        print(f"Respuesta  : {_save('descarga', response)}")
        return

    OUTPUT.mkdir(parents=True, exist_ok=True)
    package = OUTPUT / f"{args.id_paquete}.zip"
    package.write_bytes(result.content)

    with zipfile.ZipFile(package) as archive:
        names = archive.namelist()

    print(f"Paquete    : {package}")
    print(f"Archivos   : {len(names)}")
    for name in names[:10]:
        print(f"  {name}")
    if len(names) > 10:
        print(f"  ... y {len(names) - 10} más")


def _date(value: str) -> date:
    for pattern in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            pass

    raise argparse.ArgumentTypeError(
        f"Fecha inválida: {value} (use dd/mm/aaaa)"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prueba_sat",
        description="Prueba manual del web service de descarga masiva del SAT.",
    )
    parser.add_argument("--cer", required=True, help="Archivo .cer de la e.firma")
    parser.add_argument("--key", required=True, help="Archivo .key de la e.firma")

    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("autenticar", help="Solo obtener el token")

    request = commands.add_parser("solicitar", help="Crear una solicitud")
    request.add_argument("--desde", type=_date, help="dd/mm/aaaa (por defecto ayer)")
    request.add_argument("--hasta", type=_date, help="dd/mm/aaaa (por defecto = desde)")
    request.add_argument("--emitidos", action="store_true", help="Emitidos (por defecto recibidos)")
    request.add_argument("--xml", action="store_true", help="XML (por defecto Metadata)")

    verify = commands.add_parser("verificar", help="Consultar una solicitud")
    verify.add_argument("id_solicitud")

    download = commands.add_parser("descargar", help="Descargar un paquete")
    download.add_argument("id_paquete")

    return parser


COMMANDS = {
    "autenticar": cmd_autenticar,
    "solicitar": cmd_solicitar,
    "verificar": cmd_verificar,
    "descargar": cmd_descargar,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        fiel = _load_fiel(args)
        COMMANDS[args.command](fiel, args)
    except (FielError, SatServiceError, RuntimeError, ValueError) as error:
        print(f"\nERROR: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

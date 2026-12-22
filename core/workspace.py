"""
===============================================================================
SAT Downloader Pro
Archivo    : core/workspace.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Lo que comparten las pantallas y el comando scripts/descarga.py:
    rutas, configuración (carpeta de XML, descarga programada), e.firmas
    guardadas, registro de descargas y el candado que evita dos descargas
    a la vez.
===============================================================================
"""

from __future__ import annotations

import ctypes
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from core.profile import Profile
from database.download_store import DownloadStore
from sat.credential_store import CredentialStore
from sat.download_flow import DownloadFlow
from sat.fiel import Fiel
from sat.sat_gateway import SatGateway
from sat.schedule import ScheduleSettings
from sat.xml_organizer import XmlOrganizer
from shared.paths import Paths

CONFIG_KEY = "carpeta_cfdi"
SCHEDULE_KEY = "programacion"

# Un candado más viejo que esto es de una corrida que terminó mal.
STALE_LOCK_HOURS = 14


class BusyError(RuntimeError):
    """Ya hay otra descarga trabajando."""


def _process_alive(pid: int) -> bool:
    """¿Sigue abierto ese proceso? Ante la duda, sí."""

    if os.name != "nt":
        return True
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x1000, False, pid)  # solo consultar
    if not handle:
        return ctypes.get_last_error() != 87  # 87: ese proceso no existe
    try:
        code = ctypes.c_ulong()
        if not kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
            return True
        return code.value == 259  # todavía trabajando
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def _lock_in_use(path: Path) -> bool:
    """
    El candado no cuenta si es muy viejo o si quien lo puso ya se cerró
    (por ejemplo, si se apagó la computadora a media descarga).
    """

    try:
        age = datetime.now() - datetime.fromtimestamp(path.stat().st_mtime)
        owner = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    if age >= timedelta(hours=STALE_LOCK_HOURS):
        return False
    return not owner.isdigit() or _process_alive(int(owner))


class _Lock:
    def __init__(self, path: Path) -> None:
        self.path = path

    def __enter__(self) -> "_Lock":
        self.path.parent.mkdir(parents=True, exist_ok=True)

        if self.path.exists():
            if _lock_in_use(self.path):
                raise BusyError("Ya hay otra descarga trabajando; espere a que termine.")
            self.path.unlink(missing_ok=True)

        try:
            handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as error:
            raise BusyError("Ya hay otra descarga trabajando; espere a que termine.") from error

        os.write(handle, str(os.getpid()).encode("ascii"))
        os.close(handle)
        return self

    def __exit__(self, *exc) -> None:
        self.path.unlink(missing_ok=True)


@dataclass(slots=True)
class Workspace:
    database_file: Path
    config_file: Path
    credentials_file: Path
    lock_file: Path
    log_file: Path
    packages_dir: Path
    default_cfdi_dir: Path
    profile: Profile = field(default_factory=Profile)

    @classmethod
    def default(cls) -> "Workspace":
        return cls(
            database_file=Paths.DATABASE_FILE,
            config_file=Paths.CONFIG_FILE,
            credentials_file=Paths.DATA / "efirmas.json",
            lock_file=Paths.DATA / "descarga.lock",
            log_file=Paths.LOGS / "descarga_programada.log",
            packages_dir=Paths.DOWNLOADS / "paquetes",
            default_cfdi_dir=Paths.DOWNLOADS / "DescargaMasiva",
            profile=Profile.load(),
        )

    # -- configuración ----------------------------------------------------

    def read_config(self) -> dict:
        try:
            return json.loads(self.config_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def write_config(self, config: dict) -> None:
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @property
    def cfdi_folder(self) -> Path:
        if self.profile.restricted and self.profile.folder:
            return Path(self.profile.folder)
        value = self.read_config().get(CONFIG_KEY)
        return Path(value) if value else self.default_cfdi_dir

    def set_cfdi_folder(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        config = self.read_config()
        config[CONFIG_KEY] = str(folder)
        self.write_config(config)

    def schedule_settings(self) -> ScheduleSettings | None:
        data = self.read_config().get(SCHEDULE_KEY)
        return ScheduleSettings.from_dict(data) if data else None

    def save_schedule(self, settings: ScheduleSettings) -> None:
        settings.validate()
        config = self.read_config()
        config[SCHEDULE_KEY] = settings.to_dict()
        self.write_config(config)

    def clear_schedule(self) -> None:
        config = self.read_config()
        config.pop(SCHEDULE_KEY, None)
        self.write_config(config)

    # -- e.firma, registro y flujo ----------------------------------------

    def credentials(self) -> CredentialStore:
        return CredentialStore(self.credentials_file)

    def open_store(self) -> DownloadStore:
        return DownloadStore(self.database_file)

    def flow(self, store: DownloadStore, fiel: Fiel, gateway=None) -> DownloadFlow:
        return DownloadFlow(
            gateway=gateway or SatGateway(fiel),
            store=store,
            organizer=XmlOrganizer(self.cfdi_folder),
            packages_dir=self.packages_dir,
        )

    def lock(self) -> _Lock:
        return _Lock(self.lock_file)

    def is_busy(self) -> bool:
        return _lock_in_use(self.lock_file)

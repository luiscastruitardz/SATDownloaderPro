"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/credential_store.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Guarda la e.firma de cada empresa para las descargas programadas:
    rutas del .cer y .key y la contraseña cifrada con la protección de
    datos de Windows (DPAPI). Solo la misma cuenta de Windows, en la misma
    computadora, puede descifrarla. Nunca se escribe la contraseña en claro.
===============================================================================
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from sat.fiel import Fiel, FielError

_ENTROPY = b"SATDownloaderPro/e.firma/v1"


class CredentialError(RuntimeError):
    """No se pudo guardar o leer la e.firma guardada."""


# ----------------------------------------------------------------------
# DPAPI (Windows)
# ----------------------------------------------------------------------


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_Blob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise CredentialError("Guardar la contraseña solo está disponible en Windows.")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    source, _keep_source = _blob(data)
    entropy, _keep_entropy = _blob(_ENTROPY)
    output = _Blob()
    flags = 0x01  # CRYPTPROTECT_UI_FORBIDDEN: nunca mostrar ventanas.

    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = function(
        ctypes.byref(source),
        None,
        ctypes.byref(entropy),
        None,
        None,
        flags,
        ctypes.byref(output),
    )

    if not ok:
        raise CredentialError(
            "Windows no pudo "
            + ("proteger" if protect else "leer")
            + " la contraseña guardada"
            + ("" if protect else "; vuelva a guardar la e.firma")
            + "."
        )

    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel32.LocalFree(output.pbData)


def protect(secret: str) -> str:
    return base64.b64encode(_dpapi(secret.encode("utf-8"), True)).decode("ascii")


def unprotect(token: str) -> str:
    return _dpapi(base64.b64decode(token), False).decode("utf-8")


# ----------------------------------------------------------------------


@dataclass(slots=True)
class SavedFiel:
    rfc: str
    name: str
    cer: Path | None
    key: Path | None
    valid_until: str

    @property
    def has_fiel(self) -> bool:
        return self.cer is not None and self.key is not None


class CredentialStore:
    """Archivo con las e.firmas guardadas (data/efirmas.json)."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except json.JSONDecodeError as error:
            raise CredentialError(f"El archivo {self.path} está dañado.") from error

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.path)

    def save(self, cer: Path, key: Path, password: str) -> SavedFiel:
        """Comprueba la e.firma con la contraseña y la guarda."""

        fiel = Fiel.from_files(cer, key, password)

        if not fiel.is_current():
            raise FielError("La e.firma no está vigente.")

        data = self._read()
        data[fiel.rfc] = {
            "nombre": fiel.name,
            "cer": str(Path(cer).resolve()),
            "key": str(Path(key).resolve()),
            "vigencia": fiel.valid_until.strftime("%Y-%m-%d"),
            "password": protect(password),
        }
        self._write(data)

        return self._saved(fiel.rfc, data[fiel.rfc])

    def add_company(self, rfc: str, name: str) -> None:
        """Empresa sin e.firma (equipos de pólizas): solo para guardar su CIEC."""

        data = self._read()
        item = data.setdefault(rfc.upper(), {})
        if name and not item.get("nombre"):
            item["nombre"] = name
        self._write(data)

    def list(self) -> list[SavedFiel]:
        return [self._saved(rfc, item) for rfc, item in sorted(self._read().items())]

    def remove(self, rfc: str) -> bool:
        data = self._read()
        if data.pop(rfc.upper(), None) is None:
            return False
        self._write(data)
        return True

    # -- contraseña CIEC (para el portal del SAT) -------------------------

    def save_ciec(self, rfc: str, ciec: str) -> None:
        """Guarda la CIEC protegida con el usuario de Windows (como la e.firma)."""

        data = self._read()
        item = data.get(rfc.upper())
        if item is None:
            raise CredentialError(f"Primero guarde la e.firma de {rfc}.")
        item["ciec"] = protect(ciec)
        self._write(data)

    def ciec(self, rfc: str) -> str:
        """La CIEC guardada, o cadena vacía si no hay."""

        token = self._read().get(rfc.upper(), {}).get("ciec", "")
        if not token:
            return ""
        try:
            return unprotect(token)
        except (CredentialError, ValueError):
            return ""  # se guardó con otro usuario de Windows

    def forget_ciec(self, rfc: str) -> None:
        data = self._read()
        item = data.get(rfc.upper())
        if item and item.pop("ciec", None) is not None:
            self._write(data)

    def load(self, rfc: str) -> Fiel:
        """Abre la e.firma guardada sin pedir nada al usuario."""

        item = self._read().get(rfc.upper())

        if item is None:
            raise CredentialError(
                f"No hay e.firma guardada para {rfc}. "
                "Guárdela con: python scripts/descarga.py guardar-efirma"
            )

        if not item.get("cer") or not item.get("key") or not item.get("password"):
            raise CredentialError(f"{rfc} no tiene e.firma guardada en esta computadora.")

        try:
            return Fiel.from_files(item["cer"], item["key"], unprotect(item["password"]))
        except FileNotFoundError as error:
            raise CredentialError(
                f"No se encontró el archivo de la e.firma: {error.filename}"
            ) from error

    @staticmethod
    def _saved(rfc: str, item: dict) -> SavedFiel:
        return SavedFiel(
            rfc=rfc,
            name=item.get("nombre", ""),
            cer=Path(item["cer"]) if item.get("cer") else None,
            key=Path(item["key"]) if item.get("key") else None,
            valid_until=item.get("vigencia", ""),
        )

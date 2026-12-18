"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/xml_organizer.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Acomoda el contenido de un paquete del SAT con el mismo formato que
    usa DM4, para que las dos aplicaciones compartan carpeta sin duplicar:

        <carpeta>\\Recibidos\\<RFC>\\2026-12\\<uuid>.xml
        <carpeta>\\Emitidos\\<RFC>\\2026-12\\<uuid>.xml
        <carpeta>\\RecibidosMetadata\\<RFC>\\2026-12\\<paquete>.txt

    El mes del XML es el de su fecha de emisión; el de la Metadata, el del
    inicio del periodo pedido. Un XML que no se puede leer va a
    "Sin clasificar" con su nombre original; nunca se pierde. Si ya existe
    un archivo con ese nombre (por ejemplo, de DM4), no se sobrescribe.
===============================================================================
"""

from __future__ import annotations

import io
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from lxml import etree

from models.enums import DownloadDirection

DIRECTION_FOLDER = {
    DownloadDirection.RECEIVED: "Recibidos",
    DownloadDirection.ISSUED: "Emitidos",
}

METADATA_FOLDER = {
    DownloadDirection.RECEIVED: "RecibidosMetadata",
    DownloadDirection.ISSUED: "EmitidosMetadata",
}
UNSORTED_FOLDER = "Sin clasificar"

# Un CFDI real pesa kilobytes; esto solo protege contra un ZIP dañado.
MAX_MEMBER_BYTES = 50 * 1024 * 1024

_UUID = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")
_SAFE_NAME = re.compile(r"[^0-9A-Za-z._-]")

_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    huge_tree=False,
    remove_blank_text=False,
)


class OrganizerError(RuntimeError):
    """El paquete no se pudo abrir."""


@dataclass(slots=True)
class CfdiInfo:
    uuid: str
    issue_date: datetime
    issuer_rfc: str
    receiver_rfc: str


@dataclass(slots=True)
class SavedCfdi:
    info: CfdiInfo
    path: Path
    is_new: bool
    """False si ya existía un archivo con ese UUID en la carpeta."""


@dataclass(slots=True)
class OrganizeResult:
    cfdis: list[SavedCfdi] = field(default_factory=list)
    unsorted: list[Path] = field(default_factory=list)
    metadata: list[Path] = field(default_factory=list)

    @property
    def new_count(self) -> int:
        return sum(1 for item in self.cfdis if item.is_new)

    @property
    def repeated_count(self) -> int:
        return sum(1 for item in self.cfdis if not item.is_new)

    @property
    def file_count(self) -> int:
        return len(self.cfdis) + len(self.unsorted) + len(self.metadata)


def _local(tag) -> str:
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def read_cfdi_info(content: bytes) -> CfdiInfo:
    """
    Lee UUID, fecha y RFC de emisor y receptor de un CFDI 3.3 o 4.0.

    Lanza ValueError si el XML no es un CFDI timbrado.
    """

    try:
        root = etree.fromstring(content, _PARSER)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"XML inválido: {error}") from error

    if _local(root.tag) != "Comprobante":
        raise ValueError("El XML no es un comprobante (CFDI).")

    issuer_rfc = receiver_rfc = uuid = ""

    for child in root:
        name = _local(child.tag)
        if name == "Emisor":
            issuer_rfc = child.get("Rfc", "")
        elif name == "Receptor":
            receiver_rfc = child.get("Rfc", "")

    for element in root.iter():
        if _local(element.tag) == "TimbreFiscalDigital":
            uuid = element.get("UUID", "")
            break

    uuid = uuid.strip().upper()

    if not _UUID.match(uuid):
        raise ValueError("El CFDI no tiene timbre fiscal (UUID).")

    try:
        issue_date = datetime.fromisoformat(root.get("Fecha", "").strip())
    except ValueError as error:
        raise ValueError("El CFDI no tiene una fecha válida.") from error

    return CfdiInfo(
        uuid=uuid,
        issue_date=issue_date,
        issuer_rfc=issuer_rfc.strip().upper(),
        receiver_rfc=receiver_rfc.strip().upper(),
    )


def _write_new(target: Path, content: bytes) -> bool:
    """Escribe el archivo si no existe; devuelve False si ya estaba."""

    if target.exists():
        return False

    target.parent.mkdir(parents=True, exist_ok=True)

    # Escribir aparte y luego mover evita dejar un XML a medias.
    handle, temporary = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(content)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise

    return True


def write_error(folder: Path) -> OSError | None:
    """None si se puede crear un archivo en la carpeta; si no, el error (por ejemplo, red de solo lectura)."""

    try:
        folder.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=folder, suffix=".tmp")
        os.close(handle)
        Path(temporary).unlink()
        return None
    except OSError as error:
        return error


def metadata_excel_beside(target: Path) -> Path | None:
    """Excel de la metadata junto al .txt; si falla, el .txt queda igual."""

    excel = target.with_suffix(".xlsx")
    if excel.exists():
        return excel
    try:
        from reports.metadata_excel import metadata_to_excel

        return metadata_to_excel(target, excel)
    except Exception:  # noqa: BLE001 - el Excel es un extra; el .txt ya quedó
        logging.getLogger(__name__).exception("No se pudo crear el Excel de %s", target)
        return None


def _safe_name(name: str) -> str:
    cleaned = _SAFE_NAME.sub("_", Path(name).name).strip("._")
    return cleaned or "archivo"


class XmlOrganizer:
    """Guarda en carpetas los comprobantes de un paquete del SAT."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)

    def cfdi_folder(
        self,
        rfc: str,
        direction: DownloadDirection,
        issue_date: datetime,
    ) -> Path:
        return self.base_dir / DIRECTION_FOLDER[direction] / rfc / f"{issue_date:%Y-%m}"

    def metadata_folder(
        self,
        rfc: str,
        direction: DownloadDirection,
        month: datetime,
    ) -> Path:
        return self.base_dir / METADATA_FOLDER[direction] / rfc / f"{month:%Y-%m}"

    def unsorted_folder(self, rfc: str, direction: DownloadDirection) -> Path:
        return self.base_dir / DIRECTION_FOLDER[direction] / rfc / UNSORTED_FOLDER

    def organize(
        self,
        package: bytes,
        rfc: str,
        direction: DownloadDirection,
        package_id: str,
        period: tuple[datetime, datetime] | None = None,
    ) -> OrganizeResult:
        """Acomoda todos los archivos de un paquete ZIP del SAT."""

        result = OrganizeResult()

        try:
            archive = ZipFile(io.BytesIO(package))
        except BadZipFile as error:
            raise OrganizerError("El paquete del SAT no es un ZIP válido.") from error

        with archive:
            members = [m for m in archive.infolist() if not m.is_dir()]

            for number, member in enumerate(members, start=1):
                if member.file_size > MAX_MEMBER_BYTES:
                    raise OrganizerError(
                        f"El archivo {member.filename} del paquete es demasiado grande."
                    )

                content = archive.read(member)
                suffix = Path(member.filename).suffix.lower()

                if suffix == ".xml":
                    self._save_xml(content, member.filename, rfc, direction, result)
                elif suffix == ".txt":
                    self._save_metadata(
                        content, rfc, direction, package_id, period,
                        number if len(members) > 1 else 0, result,
                    )
                else:
                    target = self.unsorted_folder(rfc, direction) / _safe_name(
                        member.filename
                    )
                    _write_new(target, content)
                    result.unsorted.append(target)

        return result

    def save_xml(
        self,
        content: bytes,
        original_name: str,
        rfc: str,
        direction: DownloadDirection,
    ) -> OrganizeResult:
        """Guarda un XML suelto (por ejemplo, bajado del portal) en su carpeta."""

        result = OrganizeResult()
        self._save_xml(content, original_name, rfc, direction, result)
        return result

    def cfdi_path(
        self, rfc: str, direction: DownloadDirection, issue_date: datetime, uuid: str
    ) -> Path:
        return self.cfdi_folder(rfc, direction, issue_date) / f"{uuid.lower()}.xml"

    def _save_xml(
        self,
        content: bytes,
        original_name: str,
        rfc: str,
        direction: DownloadDirection,
        result: OrganizeResult,
    ) -> None:
        try:
            info = read_cfdi_info(content)
        except ValueError:
            target = self.unsorted_folder(rfc, direction) / _safe_name(original_name)
            _write_new(target, content)
            result.unsorted.append(target)
            return

        target = (
            self.cfdi_folder(rfc, direction, info.issue_date)
            / f"{info.uuid.lower()}.xml"
        )
        is_new = _write_new(target, content)
        result.cfdis.append(SavedCfdi(info=info, path=target, is_new=is_new))

    def _save_metadata(
        self,
        content: bytes,
        rfc: str,
        direction: DownloadDirection,
        package_id: str,
        period: tuple[datetime, datetime] | None,
        number: int,
        result: OrganizeResult,
    ) -> None:
        name = _safe_name(package_id)
        if number:
            name = f"{name}_{number}"

        # La metadata va en la carpeta del último mes del periodo pedido.
        month = period[1] if period else datetime.now()
        target = self.metadata_folder(rfc, direction, month) / f"{name}.txt"
        _write_new(target, content)
        result.metadata.append(target)
        metadata_excel_beside(target)

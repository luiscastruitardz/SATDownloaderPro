"""
===============================================================================
SAT Downloader Pro
Archivo    : sat/download_flow.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Flujo automático de descarga masiva:

    1. solicitar(): envía la solicitud, la registra y cuida el límite del SAT
       de 2 solicitudes con los mismos parámetros de por vida.
    2. process_due(): verifica las solicitudes cuya hora de consulta ya llegó,
       con intervalos crecientes. Un error pasajero del SAT (por ejemplo
       "404 Error no controlado") no da la solicitud por perdida.
       Si pasa de Constants.STALL_HOURS en proceso, la marca como atorada.
    3. Cuando el SAT termina, descarga los paquetes, guarda el ZIP y acomoda
       los XML en carpetas (sat/xml_organizer.py).
===============================================================================
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Protocol

from database.download_store import DownloadStore, StoredCfdi, StoredRequest
from models.enums import PackageState, SatRequestState
from sat.download_response import DownloadResponse
from sat.request_manager import SAT_DATE_FORMAT, DownloadParameters, RequestManager
from sat.request_response import RequestResponse
from sat.soap_client import SatServiceError
from sat.verify_response import VerifyResponse
from sat.xml_organizer import OrganizerError, XmlOrganizer
from shared.constants import Constants

log = logging.getLogger(__name__)

SAT_LIFETIME_LIMIT = 2

# CodEstatus del SAT: se agotaron las solicitudes de por vida con estos parámetros.
_EXHAUSTED_CODE = "5002"
"""El SAT acepta los mismos parámetros 2 veces de por vida."""

# CodEstatus que indican un problema con la e.firma: no tiene caso reintentar.
_FIEL_PROBLEMS = {"300", "301", "302", "303", "304", "305"}

_NO_DATA_CODE = "5004"


class Gateway(Protocol):
    rfc: str

    def request(self, parameters: DownloadParameters) -> RequestResponse: ...

    def verify(self, request_id: str) -> VerifyResponse: ...

    def download(self, package_id: str) -> DownloadResponse: ...


class RequestLimitError(RuntimeError):
    """Ya se usaron las 2 solicitudes permitidas con estos parámetros."""


class LastAttemptWarning(RuntimeError):
    """Queda una sola oportunidad con estos parámetros; hay que confirmarla."""


class SatRejectedError(RuntimeError):
    """El SAT no aceptó la solicitud."""

    def __init__(self, message: str, status_code: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(slots=True)
class StepReport:
    """Qué pasó con una solicitud en una vuelta de process_due()."""

    request_id: str
    state: SatRequestState
    message: str
    new_cfdis: int = 0


def fingerprint(parameters: DownloadParameters) -> str:
    """Identifica los parámetros tal como los cuenta el SAT."""

    return "|".join(
        (
            parameters.rfc,
            parameters.direction.value,
            parameters.request_type.value,
            parameters.start.strftime(SAT_DATE_FORMAT),
            parameters.end.strftime(SAT_DATE_FORMAT),
            parameters.document_type.value if parameters.document_type else "",
            parameters.document_status.value,
            ",".join(sorted(parameters.counterparts)),
            parameters.third_party_rfc,
        )
    )


def uses_left(store: DownloadStore, parameters: DownloadParameters) -> int:
    """Cuántas veces más se pueden pedir estos parámetros (según el registro)."""

    key = fingerprint(parameters)
    if store.is_exhausted(key):
        return 0
    return max(SAT_LIFETIME_LIMIT - store.count_fingerprint(key), 0)


def _filters(parameters: DownloadParameters) -> str:
    parts = []
    if parameters.document_type:
        parts.append(f"Tipo {parameters.document_type.value}")
    parts.append(f"Estado {parameters.document_status.value}")
    if parameters.counterparts:
        parts.append("RFC " + ", ".join(parameters.counterparts))
    if parameters.third_party_rfc:
        parts.append(f"A cuenta de {parameters.third_party_rfc}")
    return "; ".join(parts)


class DownloadFlow:
    """Solicita, verifica, descarga y acomoda los CFDI del SAT."""

    def __init__(
        self,
        gateway: Gateway,
        store: DownloadStore,
        organizer: XmlOrganizer,
        packages_dir: Path | str,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.gateway = gateway
        self.store = store
        self.organizer = organizer
        self.packages_dir = Path(packages_dir)
        self._now = now
        self._manager = RequestManager()

    # ------------------------------------------------------------------
    # 1. Solicitar
    # ------------------------------------------------------------------

    def uses_left(self, parameters: DownloadParameters) -> int:
        """Cuántas veces más se pueden pedir estos parámetros (según el registro)."""

        return uses_left(self.store, self._manager.create_request(parameters))

    def request(
        self,
        parameters: DownloadParameters,
        confirm_last_attempt: bool = False,
    ) -> StoredRequest:
        validated = self._manager.create_request(parameters)

        if validated.rfc != self.gateway.rfc:
            raise ValueError(
                f"La e.firma es de {self.gateway.rfc}, no de {validated.rfc}."
            )

        key = fingerprint(validated)
        left = uses_left(self.store, validated)

        if left == 0:
            raise RequestLimitError(
                "El SAT ya no acepta estos mismos datos: solo permite pedirlos 2 veces. "
                "Cambie el periodo (aunque sea un día) para pedirlos otra vez."
            )

        if left == 1 and not confirm_last_attempt:
            raise LastAttemptWarning(
                "Estos mismos datos ya se pidieron una vez. Es la última vez que "
                "el SAT los acepta; confirme para continuar o cambie el periodo."
            )

        response = self.gateway.request(validated)

        if not response.success:
            if response.status_code == _EXHAUSTED_CODE:
                self.store.mark_exhausted(key, self._now())
            raise SatRejectedError(
                f"El SAT no aceptó la solicitud: {response.status_code} "
                f"{response.message}".strip(),
                response.status_code,
            )

        now = self._now()
        stored = StoredRequest(
            request_id=response.request_id.strip(),
            rfc=validated.rfc,
            direction=validated.direction,
            request_type=validated.request_type,
            start_at=validated.start,
            end_at=validated.end,
            filters=_filters(validated),
            fingerprint=key,
            state=SatRequestState.PENDING,
            sat_message=response.message,
            cfdi_count=0,
            check_count=0,
            error_count=0,
            created_at=now,
            last_check_at=None,
            next_check_at=now + self._interval(0),
            finished_at=None,
        )
        self.store.add_request(stored)

        log.info("Solicitud %s aceptada (%s).", stored.request_id, key)
        return stored

    # ------------------------------------------------------------------
    # 2. Verificar y descargar lo que toque
    # ------------------------------------------------------------------

    def _own_open_requests(self) -> list[StoredRequest]:
        """
        Solo las solicitudes del RFC de esta e.firma: las de otra empresa
        las atiende el flujo con la e.firma de esa empresa.
        """

        return [item for item in self.store.open_requests() if item.rfc == self.gateway.rfc]

    def due_requests(self) -> list[StoredRequest]:
        now = self._now()
        return [
            item
            for item in self._own_open_requests()
            if item.next_check_at is None or item.next_check_at <= now
        ]

    def next_due_at(self) -> datetime | None:
        """Hora de la siguiente consulta pendiente, o None si no queda nada."""

        times = [
            item.next_check_at or self._now()
            for item in self._own_open_requests()
        ]
        return min(times) if times else None

    def process_due(self) -> list[StepReport]:
        """Atiende todas las solicitudes cuya hora de consulta ya llegó."""

        return [self.process(item.request_id) for item in self.due_requests()]

    def process(self, request_id: str, manual: bool = False) -> StepReport:
        """
        Verifica una solicitud y, si ya terminó, descarga sus paquetes.

        manual: la pidió la persona; si el SAT no ha terminado, no retrasa la
        siguiente consulta automática.
        """

        stored = before = self._get(request_id)

        if stored.state in (SatRequestState.PENDING, SatRequestState.STALLED):
            stored = self.check(request_id)
            if (
                manual
                and stored.state in (SatRequestState.PENDING, SatRequestState.STALLED)
                and before.next_check_at
                and before.next_check_at > self._now()
            ):
                self.store.update_request(
                    request_id,
                    next_check_at=before.next_check_at,
                    check_count=before.check_count,
                )

        new_cfdis = 0
        if stored.state is SatRequestState.READY:
            new_cfdis = self.download_packages(request_id)
            stored = self._get(request_id)

        return StepReport(
            request_id=request_id,
            state=stored.state,
            message=stored.sat_message,
            new_cfdis=new_cfdis,
        )

    def check(self, request_id: str) -> StoredRequest:
        stored = self._get(request_id)
        now = self._now()

        try:
            result = self.gateway.verify(request_id)
        except SatServiceError as error:
            return self._transient(stored, str(error))

        if not result.success:
            if result.status_code in _FIEL_PROBLEMS:
                raise SatRejectedError(
                    f"El SAT rechazó la e.firma: {result.status_code} {result.message}",
                    result.status_code,
                )
            return self._transient(
                stored,
                f"El SAT respondió {result.status_code} {result.message}".strip(),
            )

        common = dict(
            check_count=stored.check_count + 1,
            error_count=0,
            last_check_at=now,
        )

        if result.is_finished:
            for package_id in result.packages:
                self.store.add_package(package_id, request_id, now)

            if result.packages:
                self.store.update_request(
                    request_id,
                    state=SatRequestState.READY,
                    sat_message=result.status_text,
                    cfdi_count=result.number_of_cfdis,
                    next_check_at=now,
                    **common,
                )
            else:
                self._finish(
                    stored, SatRequestState.EMPTY, "Terminada sin paquetes.", common
                )

        elif result.is_failed:
            state = (
                SatRequestState.EMPTY
                if result.request_status_code == _NO_DATA_CODE
                else SatRequestState.FAILED
            )
            self._finish(stored, state, result.status_text, common)

        else:
            # Aceptada o en proceso: seguir esperando.
            self._keep_waiting(stored, result.status_text or "En proceso", common)

        return self._get(request_id)

    def download_packages(self, request_id: str) -> int:
        """Descarga los paquetes pendientes; devuelve cuántos CFDI nuevos guardó."""

        stored = self._get(request_id)
        now = self._now()
        new_cfdis = 0

        for package in self.store.packages_for(request_id):
            if package.state is not PackageState.PENDING:
                continue

            try:
                response = self.gateway.download(package.package_id)
            except SatServiceError as error:
                response = DownloadResponse(success=False, message=str(error))

            if not response.success:
                attempts = package.attempts + 1
                self.store.update_package(
                    package.package_id,
                    attempts=attempts,
                    sat_message=response.message or "No se pudo descargar.",
                    state=(
                        PackageState.FAILED
                        if attempts >= Constants.MAX_PACKAGE_ATTEMPTS
                        else PackageState.PENDING
                    ),
                )
                continue

            zip_path = self._save_zip(stored, package.package_id, response.content)

            try:
                organized = self.organizer.organize(
                    response.content,
                    stored.rfc,
                    stored.direction,
                    package.package_id,
                    period=(stored.start_at, stored.end_at),
                )
            except OrganizerError as error:
                self.store.update_package(
                    package.package_id,
                    attempts=package.attempts + 1,
                    state=PackageState.FAILED,
                    sat_message=str(error),
                    zip_path=str(zip_path),
                )
                continue

            for saved in organized.cfdis:
                added = self.store.add_cfdi(
                    StoredCfdi(
                        uuid=saved.info.uuid,
                        rfc=stored.rfc,
                        direction=stored.direction,
                        issue_date=saved.info.issue_date,
                        issuer_rfc=saved.info.issuer_rfc,
                        receiver_rfc=saved.info.receiver_rfc,
                        path=str(saved.path),
                        package_id=package.package_id,
                        saved_at=now,
                    )
                )
                new_cfdis += int(added)

            self.store.update_package(
                package.package_id,
                state=PackageState.DOWNLOADED,
                attempts=package.attempts + 1,
                zip_path=str(zip_path),
                file_count=organized.file_count,
                sat_message=(
                    f"{organized.file_count} archivos"
                    + (
                        f", {len(organized.unsorted)} sin clasificar"
                        if organized.unsorted
                        else ""
                    )
                ),
                downloaded_at=now,
            )

        self._update_after_downloads(stored)
        return new_cfdis

    # ------------------------------------------------------------------

    def _update_after_downloads(self, stored: StoredRequest) -> None:
        packages = self.store.packages_for(stored.request_id)
        now = self._now()

        if not packages:
            # No debería pasar (el SAT siempre manda paquetes al terminar),
            # pero sin paquetes no hay nada que esperar.
            self.store.update_request(
                stored.request_id,
                state=SatRequestState.EMPTY,
                sat_message="Terminada sin paquetes por descargar.",
                finished_at=now,
                next_check_at=None,
            )
        elif all(p.state is PackageState.DOWNLOADED for p in packages):
            self.store.update_request(
                stored.request_id,
                state=SatRequestState.DOWNLOADED,
                sat_message=f"{len(packages)} paquete(s) descargado(s).",
                finished_at=now,
                next_check_at=None,
            )
        elif packages and all(p.state is not PackageState.PENDING for p in packages):
            failed = sum(1 for p in packages if p.state is PackageState.FAILED)
            self.store.update_request(
                stored.request_id,
                state=SatRequestState.FAILED,
                sat_message=f"{failed} paquete(s) no se pudieron descargar.",
                finished_at=now,
                next_check_at=None,
            )
        else:
            attempts = max((p.attempts for p in packages), default=0)
            self.store.update_request(
                stored.request_id,
                next_check_at=now + self._interval(attempts),
            )

    def _transient(self, stored: StoredRequest, message: str) -> StoredRequest:
        log.warning("Error pasajero al verificar %s: %s", stored.request_id, message)

        common = dict(
            check_count=stored.check_count + 1,
            error_count=stored.error_count + 1,
            last_check_at=self._now(),
        )
        self._keep_waiting(
            stored,
            f"{message} (se vuelve a intentar más tarde)",
            common,
        )
        return self._get(stored.request_id)

    def _keep_waiting(self, stored: StoredRequest, message: str, common: dict) -> None:
        now = self._now()
        age = now - stored.created_at

        if age >= timedelta(hours=Constants.GIVE_UP_HOURS):
            self._finish(
                stored,
                SatRequestState.FAILED,
                f"El SAT no la terminó en {Constants.GIVE_UP_HOURS} horas. "
                "Pídala de nuevo con otro periodo.",
                common,
            )
            return

        state = (
            SatRequestState.STALLED
            if age >= timedelta(hours=Constants.STALL_HOURS)
            else SatRequestState.PENDING
        )

        if state is SatRequestState.STALLED:
            message = (
                f"{message}. Lleva más de {Constants.STALL_HOURS} horas; "
                "si la necesita pronto, pídala con otro periodo."
            )

        self.store.update_request(
            stored.request_id,
            state=state,
            sat_message=message,
            next_check_at=now + self._interval(common["check_count"]),
            **common,
        )

    def _finish(
        self,
        stored: StoredRequest,
        state: SatRequestState,
        message: str,
        common: dict,
    ) -> None:
        self.store.update_request(
            stored.request_id,
            state=state,
            sat_message=message,
            finished_at=self._now(),
            next_check_at=None,
            **common,
        )

    def _save_zip(self, stored: StoredRequest, package_id: str, content: bytes) -> Path:
        folder = self.packages_dir / stored.rfc
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{package_id}.zip"
        target.write_bytes(content)
        return target

    def _get(self, request_id: str) -> StoredRequest:
        stored = self.store.get_request(request_id)
        if stored is None:
            raise KeyError(f"No existe la solicitud {request_id} en el registro.")
        return stored

    @staticmethod
    def _interval(checks_done: int) -> timedelta:
        steps = Constants.CHECK_INTERVALS_MINUTES
        return timedelta(minutes=steps[min(checks_done, len(steps) - 1)])


__all__ = [
    "DownloadFlow",
    "LastAttemptWarning",
    "RequestLimitError",
    "SatRejectedError",
    "StepReport",
    "fingerprint",
]

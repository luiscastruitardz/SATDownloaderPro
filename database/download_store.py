"""
===============================================================================
SAT Downloader Pro
Archivo    : database/download_store.py
Versión    : 1.0.0
Autor      : Luis Castruita

Descripción:
    Registro de solicitudes de descarga masiva, sus paquetes y los CFDI
    guardados. Lo usa el flujo automático (sat/download_flow.py).

    Recibe la ruta de la base de datos para que las pruebas usen la suya
    y nunca toquen data/SATDownloader.db.
===============================================================================
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from models.enums import DownloadDirection, PackageState, RequestType, SatRequestState

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS sat_requests
    (
        request_id      TEXT PRIMARY KEY,
        rfc             TEXT NOT NULL,
        direction       TEXT NOT NULL,
        request_type    TEXT NOT NULL,
        start_at        TEXT NOT NULL,
        end_at          TEXT NOT NULL,
        filters         TEXT NOT NULL DEFAULT '',
        fingerprint     TEXT NOT NULL,
        state           TEXT NOT NULL,
        sat_message     TEXT NOT NULL DEFAULT '',
        cfdi_count      INTEGER NOT NULL DEFAULT 0,
        check_count     INTEGER NOT NULL DEFAULT 0,
        error_count     INTEGER NOT NULL DEFAULT 0,
        created_at      TEXT NOT NULL,
        last_check_at   TEXT,
        next_check_at   TEXT,
        finished_at     TEXT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_sat_requests_fingerprint
    ON sat_requests (fingerprint)
    """,
    """
    CREATE TABLE IF NOT EXISTS sat_packages
    (
        package_id      TEXT PRIMARY KEY,
        request_id      TEXT NOT NULL
                        REFERENCES sat_requests (request_id),
        state           TEXT NOT NULL,
        zip_path        TEXT NOT NULL DEFAULT '',
        file_count      INTEGER NOT NULL DEFAULT 0,
        attempts        INTEGER NOT NULL DEFAULT 0,
        sat_message     TEXT NOT NULL DEFAULT '',
        created_at      TEXT NOT NULL,
        downloaded_at   TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS cfdi_files
    (
        uuid            TEXT NOT NULL,
        rfc             TEXT NOT NULL,
        direction       TEXT NOT NULL,
        issue_date      TEXT NOT NULL,
        issuer_rfc      TEXT NOT NULL,
        receiver_rfc    TEXT NOT NULL,
        path            TEXT NOT NULL,
        package_id      TEXT NOT NULL,
        saved_at        TEXT NOT NULL,
        PRIMARY KEY (uuid, rfc, direction)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS covered_days
    (
        rfc             TEXT NOT NULL,
        direction       TEXT NOT NULL,
        request_type    TEXT NOT NULL,
        day             TEXT NOT NULL,
        covered_until   TEXT NOT NULL,
        row_count       INTEGER NOT NULL DEFAULT 0,
        source          TEXT NOT NULL,
        saved_at        TEXT NOT NULL,
        PRIMARY KEY (rfc, direction, request_type, day)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS exhausted_requests
    (
        fingerprint     TEXT PRIMARY KEY,
        noted_at        TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS scheduled_runs
    (
        run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
        rfc             TEXT NOT NULL,
        run_date        TEXT NOT NULL,
        started_at      TEXT NOT NULL,
        finished_at     TEXT,
        requested       INTEGER NOT NULL DEFAULT 0,
        skipped         INTEGER NOT NULL DEFAULT 0,
        result          TEXT NOT NULL,
        detail          TEXT NOT NULL DEFAULT ''
    )
    """,
)


@dataclass(slots=True)
class StoredRequest:
    request_id: str
    rfc: str
    direction: DownloadDirection
    request_type: RequestType
    start_at: datetime
    end_at: datetime
    filters: str
    fingerprint: str
    state: SatRequestState
    sat_message: str
    cfdi_count: int
    check_count: int
    error_count: int
    created_at: datetime
    last_check_at: datetime | None
    next_check_at: datetime | None
    finished_at: datetime | None


@dataclass(slots=True)
class StoredPackage:
    package_id: str
    request_id: str
    state: PackageState
    zip_path: str
    file_count: int
    attempts: int
    sat_message: str
    created_at: datetime
    downloaded_at: datetime | None


@dataclass(slots=True)
class StoredCfdi:
    uuid: str
    rfc: str
    direction: DownloadDirection
    issue_date: datetime
    issuer_rfc: str
    receiver_rfc: str
    path: str
    package_id: str
    saved_at: datetime


def _date(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _text(value):
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if hasattr(value, "value"):
        return value.value
    return value


_REQUEST_COLUMNS = (
    "request_id", "rfc", "direction", "request_type", "start_at", "end_at",
    "filters", "fingerprint", "state", "sat_message", "cfdi_count",
    "check_count", "error_count", "created_at", "last_check_at",
    "next_check_at", "finished_at",
)

_PACKAGE_COLUMNS = (
    "package_id", "request_id", "state", "zip_path", "file_count",
    "attempts", "sat_message", "created_at", "downloaded_at",
)


class DownloadStore:
    """Acceso a las tablas del flujo de descarga."""

    def __init__(self, database_file: Path | str) -> None:
        path = Path(database_file)
        path.parent.mkdir(parents=True, exist_ok=True)

        self._connection = sqlite3.connect(path, timeout=30)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")

        with self._connection:
            for sql in _SCHEMA:
                self._connection.execute(sql)

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "DownloadStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Solicitudes
    # ------------------------------------------------------------------

    def add_request(self, request: StoredRequest) -> None:
        values = [_text(getattr(request, name)) for name in _REQUEST_COLUMNS]
        with self._connection:
            self._connection.execute(
                f"INSERT INTO sat_requests ({', '.join(_REQUEST_COLUMNS)}) "
                f"VALUES ({', '.join('?' for _ in _REQUEST_COLUMNS)})",
                values,
            )

    def get_request(self, request_id: str) -> StoredRequest | None:
        row = self._connection.execute(
            "SELECT * FROM sat_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        return self._request(row) if row else None

    def list_requests(self) -> list[StoredRequest]:
        rows = self._connection.execute(
            "SELECT * FROM sat_requests ORDER BY created_at DESC"
        ).fetchall()
        return [self._request(row) for row in rows]

    def open_requests(self) -> list[StoredRequest]:
        """Solicitudes con trabajo pendiente, de la más antigua a la más nueva."""

        states = [s.value for s in SatRequestState if s.is_open]
        rows = self._connection.execute(
            "SELECT * FROM sat_requests "
            f"WHERE state IN ({', '.join('?' for _ in states)}) "
            "ORDER BY created_at",
            states,
        ).fetchall()
        return [self._request(row) for row in rows]

    def cancel_request(self, request_id: str, now: datetime) -> bool:
        """
        Deja de revisar una solicitud abierta. El SAT no permite cancelar:
        allá sigue contando como pedida, solo la app deja de atenderla.
        """

        open_states = [s.value for s in SatRequestState if s.is_open]
        with self._connection:
            cursor = self._connection.execute(
                "UPDATE sat_requests SET state = ?, sat_message = ?, finished_at = ?, "
                "next_check_at = NULL "
                f"WHERE request_id = ? AND state IN ({', '.join('?' for _ in open_states)})",
                [
                    SatRequestState.CANCELLED.value,
                    "Cancelada por el usuario",
                    _text(now),
                    request_id,
                    *open_states,
                ],
            )
        return cursor.rowcount == 1

    def count_fingerprint(self, fingerprint: str) -> int:
        """Cuántas veces se aceptó ya una solicitud con estos parámetros."""

        row = self._connection.execute(
            "SELECT COUNT(*) FROM sat_requests WHERE fingerprint = ?",
            (fingerprint,),
        ).fetchone()
        return int(row[0])

    def mark_exhausted(self, fingerprint: str, now: datetime) -> None:
        """El SAT avisó que ya no acepta estos parámetros (aunque aquí no conste por qué)."""

        with self._connection:
            self._connection.execute(
                "INSERT OR IGNORE INTO exhausted_requests (fingerprint, noted_at) VALUES (?, ?)",
                (fingerprint, _text(now)),
            )

    def is_exhausted(self, fingerprint: str) -> bool:
        return self._connection.execute(
            "SELECT 1 FROM exhausted_requests WHERE fingerprint = ?", (fingerprint,)
        ).fetchone() is not None

    def latest_end(
        self,
        rfc: str,
        direction: DownloadDirection,
        request_type: RequestType,
    ) -> datetime | None:
        """Fin del periodo más reciente que el SAT aceptó para este tipo."""

        row = self._connection.execute(
            "SELECT MAX(end_at) FROM sat_requests "
            "WHERE rfc = ? AND direction = ? AND request_type = ?",
            (rfc, direction.value, request_type.value),
        ).fetchone()
        return _date(row[0])

    def update_request(self, request_id: str, **fields) -> None:
        unknown = set(fields) - set(_REQUEST_COLUMNS)
        if unknown or not fields:
            raise ValueError(f"Campos inválidos: {sorted(unknown)}")

        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = [_text(value) for value in fields.values()]

        with self._connection:
            self._connection.execute(
                f"UPDATE sat_requests SET {assignments} WHERE request_id = ?",
                [*values, request_id],
            )

    # ------------------------------------------------------------------
    # Paquetes
    # ------------------------------------------------------------------

    def add_package(self, package_id: str, request_id: str, now: datetime) -> bool:
        """Registra un paquete; devuelve False si ya existía."""

        with self._connection:
            cursor = self._connection.execute(
                "INSERT OR IGNORE INTO sat_packages "
                "(package_id, request_id, state, created_at) VALUES (?, ?, ?, ?)",
                (package_id, request_id, PackageState.PENDING.value, _text(now)),
            )
        return cursor.rowcount == 1

    def get_package(self, package_id: str) -> StoredPackage | None:
        row = self._connection.execute(
            "SELECT * FROM sat_packages WHERE package_id = ?",
            (package_id,),
        ).fetchone()
        return self._package(row) if row else None

    def packages_for(self, request_id: str) -> list[StoredPackage]:
        rows = self._connection.execute(
            "SELECT * FROM sat_packages WHERE request_id = ? ORDER BY package_id",
            (request_id,),
        ).fetchall()
        return [self._package(row) for row in rows]

    def update_package(self, package_id: str, **fields) -> None:
        unknown = set(fields) - set(_PACKAGE_COLUMNS)
        if unknown or not fields:
            raise ValueError(f"Campos inválidos: {sorted(unknown)}")

        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = [_text(value) for value in fields.values()]

        with self._connection:
            self._connection.execute(
                f"UPDATE sat_packages SET {assignments} WHERE package_id = ?",
                [*values, package_id],
            )

    # ------------------------------------------------------------------
    # CFDI guardados
    # ------------------------------------------------------------------

    def add_cfdi(self, cfdi: StoredCfdi) -> bool:
        """Registra un CFDI guardado; devuelve False si ya estaba."""

        with self._connection:
            cursor = self._connection.execute(
                "INSERT OR IGNORE INTO cfdi_files "
                "(uuid, rfc, direction, issue_date, issuer_rfc, receiver_rfc, "
                "path, package_id, saved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    cfdi.uuid, cfdi.rfc, cfdi.direction.value,
                    _text(cfdi.issue_date), cfdi.issuer_rfc, cfdi.receiver_rfc,
                    cfdi.path, cfdi.package_id, _text(cfdi.saved_at),
                ),
            )
        return cursor.rowcount == 1

    # ------------------------------------------------------------------
    # Validación por día
    # ------------------------------------------------------------------

    def mark_covered(
        self,
        rfc: str,
        direction: DownloadDirection,
        request_type: RequestType,
        day,
        covered_until: datetime,
        row_count: int,
        source: str,
    ) -> None:
        """Registra que un día quedó revisado completo (hasta covered_until)."""

        with self._connection:
            row = self._connection.execute(
                "SELECT covered_until FROM covered_days WHERE rfc = ? AND direction = ? "
                "AND request_type = ? AND day = ?",
                (rfc, direction.value, request_type.value, day.isoformat()),
            ).fetchone()
            if row and row[0] >= _text(covered_until):
                return
            self._connection.execute(
                "INSERT OR REPLACE INTO covered_days (rfc, direction, request_type, day, "
                "covered_until, row_count, source, saved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rfc, direction.value, request_type.value, day.isoformat(),
                    _text(covered_until), row_count, source, _text(datetime.now()),
                ),
            )

    def covered_days(self, rfc: str, since, until) -> dict:
        """{(direction, request_type, día): fin revisado} del portal."""

        rows = self._connection.execute(
            "SELECT direction, request_type, day, covered_until FROM covered_days "
            "WHERE rfc = ? AND day BETWEEN ? AND ?",
            (rfc, since.isoformat(), until.isoformat()),
        ).fetchall()
        return {
            (DownloadDirection(r[0]), RequestType(r[1]), r[2]): _date(r[3]) for r in rows
        }

    def requests_between(self, rfc: str, since: datetime, until: datetime) -> list:
        """Solicitudes del servicio web cuyo periodo toca [since, until]."""

        rows = self._connection.execute(
            "SELECT * FROM sat_requests WHERE rfc = ? AND start_at <= ? AND end_at >= ?",
            (rfc, _text(until), _text(since)),
        ).fetchall()
        return [self._request(row) for row in rows]

    def cfdi_per_day(self, rfc: str, since, until) -> dict:
        """{(direction, 'AAAA-MM-DD'): cantidad de XML guardados con esa fecha de emisión}."""

        rows = self._connection.execute(
            "SELECT direction, substr(issue_date, 1, 10), COUNT(*) FROM cfdi_files "
            "WHERE rfc = ? AND substr(issue_date, 1, 10) BETWEEN ? AND ? "
            "GROUP BY direction, substr(issue_date, 1, 10)",
            (rfc, since.isoformat(), until.isoformat()),
        ).fetchall()
        return {(DownloadDirection(r[0]), r[1]): r[2] for r in rows}

    def start_scheduled_run(self, rfc: str, started_at: datetime) -> int:
        with self._connection:
            cursor = self._connection.execute(
                "INSERT INTO scheduled_runs (rfc, run_date, started_at, result) "
                "VALUES (?, ?, ?, ?)",
                (rfc, started_at.date().isoformat(), _text(started_at), "Corriendo"),
            )
        return int(cursor.lastrowid)

    def finish_scheduled_run(
        self, run_id: int, result: str, detail: str = "", requested: int = 0,
        skipped: int = 0, finished_at: datetime | None = None,
    ) -> None:
        with self._connection:
            self._connection.execute(
                "UPDATE scheduled_runs SET finished_at = ?, result = ?, detail = ?, "
                "requested = ?, skipped = ? WHERE run_id = ?",
                (_text(finished_at or datetime.now()), result, detail, requested, skipped, run_id),
            )

    def scheduled_runs(self, rfc: str, since) -> dict:
        """{'AAAA-MM-DD': última corrida de ese día} como diccionarios."""

        rows = self._connection.execute(
            "SELECT * FROM scheduled_runs WHERE rfc = ? AND run_date >= ? ORDER BY run_id",
            (rfc, since.isoformat()),
        ).fetchall()
        return {row["run_date"]: dict(row) for row in rows}

    def count_cfdi(self, rfc: str | None = None) -> int:
        if rfc:
            row = self._connection.execute(
                "SELECT COUNT(*) FROM cfdi_files WHERE rfc = ?", (rfc,)
            ).fetchone()
        else:
            row = self._connection.execute("SELECT COUNT(*) FROM cfdi_files").fetchone()
        return int(row[0])

    # ------------------------------------------------------------------

    @staticmethod
    def _request(row: sqlite3.Row) -> StoredRequest:
        return StoredRequest(
            request_id=row["request_id"],
            rfc=row["rfc"],
            direction=DownloadDirection(row["direction"]),
            request_type=RequestType(row["request_type"]),
            start_at=datetime.fromisoformat(row["start_at"]),
            end_at=datetime.fromisoformat(row["end_at"]),
            filters=row["filters"],
            fingerprint=row["fingerprint"],
            state=SatRequestState(row["state"]),
            sat_message=row["sat_message"],
            cfdi_count=row["cfdi_count"],
            check_count=row["check_count"],
            error_count=row["error_count"],
            created_at=datetime.fromisoformat(row["created_at"]),
            last_check_at=_date(row["last_check_at"]),
            next_check_at=_date(row["next_check_at"]),
            finished_at=_date(row["finished_at"]),
        )

    @staticmethod
    def _package(row: sqlite3.Row) -> StoredPackage:
        return StoredPackage(
            package_id=row["package_id"],
            request_id=row["request_id"],
            state=PackageState(row["state"]),
            zip_path=row["zip_path"],
            file_count=row["file_count"],
            attempts=row["attempts"],
            sat_message=row["sat_message"],
            created_at=datetime.fromisoformat(row["created_at"]),
            downloaded_at=_date(row["downloaded_at"]),
        )

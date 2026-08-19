from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from database.database import DatabaseManager
from database.repositories.unit_of_work import UnitOfWork
from shared.paths import Paths


class TestUnitOfWork(unittest.TestCase):
    """Pruebas del control transaccional."""

    def test_commit_on_success(self) -> None:
        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_uow.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            database = DatabaseManager()

            try:
                with UnitOfWork(database) as manager:
                    manager.connection.execute(
                        """
                        CREATE TABLE test_uow (
                            id INTEGER PRIMARY KEY,
                            value TEXT
                        )
                        """
                    )

                    manager.connection.execute(
                        """
                        INSERT INTO test_uow (value)
                        VALUES (?)
                        """,
                        ("commit",),
                    )

                connection = sqlite3.connect(
                    database_file
                )

                try:
                    row = connection.execute(
                        """
                        SELECT value
                        FROM test_uow
                        WHERE id = 1
                        """
                    ).fetchone()
                finally:
                    connection.close()

                self.assertIsNotNone(row)
                self.assertEqual(
                    row[0],
                    "commit",
                )

            finally:
                database.disconnect()
                Paths.DATABASE_FILE = original_path

    def test_rollback_on_exception(self) -> None:
        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_uow.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            database = DatabaseManager()

            try:
                # Crear la estructura fuera de la transacción
                # que vamos a probar.
                database.connect()

                database.connection.execute(
                    """
                    CREATE TABLE test_uow (
                        id INTEGER PRIMARY KEY,
                        value TEXT
                    )
                    """
                )

                database.connection.commit()
                database.disconnect()

                # Ahora probamos rollback solamente sobre
                # la inserción de datos.
                try:
                    with UnitOfWork(database) as manager:
                        manager.connection.execute(
                            """
                            INSERT INTO test_uow (value)
                            VALUES (?)
                            """,
                            ("rollback",),
                        )

                        raise RuntimeError(
                            "error de prueba"
                        )

                except RuntimeError:
                    pass

                connection = sqlite3.connect(
                    database_file
                )

                try:
                    row = connection.execute(
                        """
                        SELECT value
                        FROM test_uow
                        WHERE value = ?
                        """,
                        ("rollback",),
                    ).fetchone()
                finally:
                    connection.close()

                self.assertIsNone(row)

            finally:
                database.disconnect()
                Paths.DATABASE_FILE = original_path

    def test_session_can_control_transaction(self) -> None:
        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_session.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            database = DatabaseManager()

            try:
                with UnitOfWork(database) as manager:
                    manager.connection.execute(
                        """
                        CREATE TABLE test_session (
                            id INTEGER PRIMARY KEY,
                            value TEXT
                        )
                        """
                    )

                    manager.connection.execute(
                        """
                        INSERT INTO test_session (value)
                        VALUES (?)
                        """,
                        ("session",),
                    )

                connection = sqlite3.connect(
                    database_file
                )

                try:
                    row = connection.execute(
                        """
                        SELECT value
                        FROM test_session
                        WHERE id = 1
                        """
                    ).fetchone()
                finally:
                    connection.close()

                self.assertIsNotNone(row)
                self.assertEqual(
                    row[0],
                    "session",
                )

            finally:
                database.disconnect()
                Paths.DATABASE_FILE = original_path

    def test_request_session_initializes_database(self) -> None:
        from database.repositories.request_session import RequestSession
        from models.entities import DownloadRequest
        from models.enums import DownloadStatus, RequestType
        from datetime import datetime
        from uuid import uuid4

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_session_database.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            try:
                with RequestSession() as manager:
                    request_id = f"REQ-UOW-{uuid4().hex[:12]}"

                    manager.create(
                        DownloadRequest(
                            request_id=request_id,
                            request_type=RequestType.XML,
                            status=DownloadStatus.READY,
                            created_at=datetime.now(),
                        )
                    )

                connection = sqlite3.connect(
                    database_file
                )

                try:
                    row = connection.execute(
                        """
                        SELECT request_id
                        FROM download_requests
                        WHERE request_id = ?
                        """,
                        (request_id,),
                    ).fetchone()
                finally:
                    connection.close()

                self.assertIsNotNone(row)
                self.assertEqual(
                    row[0],
                    request_id,
                )

            finally:
                Paths.DATABASE_FILE = original_path

if __name__ == "__main__":
    unittest.main()
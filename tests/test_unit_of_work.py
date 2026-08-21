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

    def test_request_session_closes_connection_when_initialize_fails(
        self,
    ) -> None:
        from database.repositories.request_session import (
            RequestSession,
        )

        session = RequestSession()

        database = session.manager.context.database

        original_initialize = database.initialize

        def failing_initialize() -> None:
            raise RuntimeError(
                "Error de inicialización de prueba."
            )

        database.initialize = failing_initialize

        try:
            with self.assertRaises(RuntimeError):
                with session:
                    pass

            from database.exceptions import DatabaseConnectionError

            with self.assertRaises(DatabaseConnectionError):
                database.connection

        finally:
            database.initialize = original_initialize

    def test_session_commits_request_and_packages_together(self) -> None:
        from database.repositories.request_session import RequestSession
        from models.entities import (
            DownloadPackage,
            DownloadRequest,
        )
        from models.enums import DownloadStatus, RequestType
        from datetime import datetime
        from uuid import uuid4

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_request_packages.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            request_id = f"REQ-TX-{uuid4().hex[:12]}"
            package1_id = f"PKG-TX-1-{uuid4().hex[:8]}"
            package2_id = f"PKG-TX-2-{uuid4().hex[:8]}"

            try:
                with RequestSession() as manager:
                    manager.create(
                        DownloadRequest(
                            request_id=request_id,
                            request_type=RequestType.XML,
                            status=DownloadStatus.READY,
                            created_at=datetime.now(),
                        )
                    )

                    manager.create_package(
                        DownloadPackage(
                            package_id=package1_id,
                            request_id=request_id,
                            status=DownloadStatus.READY,
                            created_at=datetime.now(),
                        )
                    )

                    manager.create_package(
                        DownloadPackage(
                            package_id=package2_id,
                            request_id=request_id,
                            status=DownloadStatus.READY,
                            created_at=datetime.now(),
                        )
                    )

                connection = sqlite3.connect(
                    database_file
                )

                try:
                    request_row = connection.execute(
                        """
                        SELECT request_id
                        FROM download_requests
                        WHERE request_id = ?
                        """,
                        (request_id,),
                    ).fetchone()

                    package_rows = connection.execute(
                        """
                        SELECT package_id
                        FROM download_packages
                        WHERE request_id = ?
                        ORDER BY package_id
                        """,
                        (request_id,),
                    ).fetchall()
                finally:
                    connection.close()

                self.assertIsNotNone(request_row)

                self.assertEqual(
                    request_row[0],
                    request_id,
                )

                self.assertEqual(
                    len(package_rows),
                    2,
                )

                self.assertEqual(
                    package_rows[0][0],
                    package1_id,
                )

                self.assertEqual(
                    package_rows[1][0],
                    package2_id,
                )

            finally:
                Paths.DATABASE_FILE = original_path

    def test_session_rolls_back_request_and_package_together(
        self,
    ) -> None:
        from datetime import datetime
        from uuid import uuid4

        from database.repositories.request_session import (
            RequestSession,
        )
        from models.entities import (
            DownloadPackage,
            DownloadRequest,
        )
        from models.enums import (
            DownloadStatus,
            RequestType,
        )

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir)
                / "test_session_rollback_request_package.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            request_id = (
                f"REQ-ROLLBACK-{uuid4().hex[:12]}"
            )
            package_id = (
                f"PKG-ROLLBACK-{uuid4().hex[:12]}"
            )

            try:
                with self.assertRaises(RuntimeError):
                    with RequestSession() as manager:
                        manager.create(
                            DownloadRequest(
                                request_id=request_id,
                                request_type=RequestType.XML,
                                status=DownloadStatus.READY,
                                created_at=datetime.now(),
                            )
                        )

                        manager.create_package(
                            DownloadPackage(
                                package_id=package_id,
                                request_id=request_id,
                                status=DownloadStatus.READY,
                                created_at=datetime.now(),
                            )
                        )

                        raise RuntimeError(
                            "Forzar rollback."
                        )

                with RequestSession() as manager:
                    self.assertIsNone(
                        manager.get(request_id)
                    )

                    self.assertEqual(
                        manager.list_packages(request_id),
                        [],
                    )

            finally:
                Paths.DATABASE_FILE = original_path

    def test_session_rolls_back_request_and_packages_together(
        self,
    ) -> None:
        from database.repositories.request_session import RequestSession
        from models.entities import (
            DownloadPackage,
            DownloadRequest,
        )
        from models.enums import DownloadStatus, RequestType
        from datetime import datetime
        from uuid import uuid4

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_request_packages_rollback.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            request_id = f"REQ-ROLLBACK-{uuid4().hex[:12]}"
            package_id = f"PKG-ROLLBACK-{uuid4().hex[:8]}"

            try:
                try:
                    with RequestSession() as manager:
                        manager.create(
                            DownloadRequest(
                                request_id=request_id,
                                request_type=RequestType.XML,
                                status=DownloadStatus.READY,
                                created_at=datetime.now(),
                            )
                        )

                        manager.create_package(
                            DownloadPackage(
                                package_id=package_id,
                                request_id=request_id,
                                status=DownloadStatus.READY,
                                created_at=datetime.now(),
                            )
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
                    request_row = connection.execute(
                        """
                        SELECT request_id
                        FROM download_requests
                        WHERE request_id = ?
                        """,
                        (request_id,),
                    ).fetchone()

                    package_row = connection.execute(
                        """
                        SELECT package_id
                        FROM download_packages
                        WHERE package_id = ?
                        """,
                        (package_id,),
                    ).fetchone()
                finally:
                    connection.close()

                self.assertIsNone(request_row)
                self.assertIsNone(package_row)

            finally:
                Paths.DATABASE_FILE = original_path

    def test_foreign_key_rejects_package_without_request(
        self,
    ) -> None:
        from database.repositories.request_session import RequestSession
        from models.entities import DownloadPackage
        from models.enums import DownloadStatus
        from datetime import datetime
        from uuid import uuid4

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_foreign_key.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            package_id = f"PKG-FK-{uuid4().hex[:12]}"
            request_id = f"REQ-NOT-FOUND-{uuid4().hex[:12]}"

            try:
                with self.assertRaises(sqlite3.IntegrityError):
                    with RequestSession() as manager:
                        manager.create_package(
                            DownloadPackage(
                                package_id=package_id,
                                request_id=request_id,
                                status=DownloadStatus.READY,
                                created_at=datetime.now(),
                            )
                        )

            finally:
                Paths.DATABASE_FILE = original_path

    def test_database_version_is_registered(self) -> None:
        from database.database import DatabaseManager
        from shared.constants import Constants

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_database_version.db"
            )

            original_path = Paths.DATABASE_FILE
            Paths.DATABASE_FILE = database_file

            database = DatabaseManager()

            try:
                database.connect()
                database.initialize()

                row = database.connection.execute(
                    """
                    SELECT database_version
                    FROM system_info
                    WHERE id = 1
                    """
                ).fetchone()

                self.assertIsNotNone(row)
                self.assertEqual(
                    row["database_version"],
                    Constants.DATABASE_VERSION,
                )

            finally:
                database.disconnect()
                Paths.DATABASE_FILE = original_path

    def test_database_migrates_existing_version_one_database(
        self,
    ) -> None:
        from database.database import DatabaseManager
        from shared.constants import Constants

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_migration_v1.db"
            )

            original_path = Paths.DATABASE_FILE
            original_version = Constants.DATABASE_VERSION

            Paths.DATABASE_FILE = database_file
            Constants.DATABASE_VERSION = 1

            try:
                database = DatabaseManager()
                database.connect()
                database.initialize()

                database.connection.execute(
                    """
                    INSERT INTO download_requests
                    (
                        request_id,
                        request_type,
                        status,
                        created_at
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        "REQ-MIGRATION-001",
                        "XML",
                        "PENDING",
                        "2026-08-20T10:00:00",
                    ),
                )

                database.connection.execute(
                    """
                    INSERT INTO download_packages
                    (
                        package_id,
                        request_id,
                        status,
                        created_at
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        "PKG-MIGRATION-001",
                        "REQ-MIGRATION-001",
                        "READY",
                        "2026-08-20T10:01:00",
                    ),
                )

                database.connection.commit()
                database.disconnect()

                Constants.DATABASE_VERSION = 2

                database = DatabaseManager()
                database.connect()
                database.initialize()

                columns = database.connection.execute(
                    """
                    PRAGMA table_info(download_packages)
                    """
                ).fetchall()

                version = database.connection.execute(
                    """
                    SELECT database_version
                    FROM system_info
                    WHERE id = 1
                    """
                ).fetchone()

                package = database.connection.execute(
                    """
                    SELECT package_id, request_id
                    FROM download_packages
                    WHERE package_id = ?
                    """,
                    ("PKG-MIGRATION-001",),
                ).fetchone()

                database.disconnect()

                column_names = [
                    column["name"]
                    for column in columns
                ]

                self.assertIn(
                    "downloaded_at",
                    column_names,
                )

                self.assertEqual(
                    version["database_version"],
                    2,
                )

                self.assertIsNotNone(package)

                self.assertEqual(
                    package["request_id"],
                    "REQ-MIGRATION-001",
                )
                database = DatabaseManager()
                database.connect()

                database.initialize()
                database.initialize()

                columns_after_reopen = database.connection.execute(
                    """
                    PRAGMA table_info(download_packages)
                    """
                ).fetchall()

                database.disconnect()

                column_names_after_reopen = [
                    column["name"]
                    for column in columns_after_reopen
                ]

                self.assertEqual(
                    column_names_after_reopen.count(
                        "downloaded_at"
                    ),
                    1,
                )

            finally:
                Constants.DATABASE_VERSION = original_version
                Paths.DATABASE_FILE = original_path

    def test_database_migration_rolls_back_on_failure(
        self,
    ) -> None:
        from database.database import DatabaseManager
        from database.schema import DatabaseSchema
        from shared.constants import Constants

        original_migrations = DatabaseSchema.MIGRATIONS
        original_version = Constants.DATABASE_VERSION

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_migration_rollback.db"
            )

            original_path = Paths.DATABASE_FILE

            Paths.DATABASE_FILE = database_file
            Constants.DATABASE_VERSION = 2

            DatabaseSchema.MIGRATIONS = {
                2: (
                    """
                    ALTER TABLE download_packages
                    ADD COLUMN downloaded_at TEXT
                    """,
                    """
                    ALTER TABLE table_that_does_not_exist
                    ADD COLUMN invalid_column TEXT
                    """,
                ),
            }

            try:
                database = DatabaseManager()
                database.connect()

                with self.assertRaises(Exception):
                    database.initialize()

                database.disconnect()
                database = DatabaseManager()
                database.connect()

                columns = database.connection.execute(
                    """
                    PRAGMA table_info(download_packages)
                    """
                ).fetchall()

                version = database.connection.execute(
                    """
                    SELECT database_version
                    FROM system_info
                    WHERE id = 1
                    """
                ).fetchone()

                database.disconnect()

                column_names = [
                    column["name"]
                    for column in columns
                ]

                self.assertNotIn(
                    "downloaded_at",
                    column_names,
                )

                self.assertIsNotNone(version)
                self.assertEqual(
                    version["database_version"],
                    1,
                )

            finally:
                DatabaseSchema.MIGRATIONS = original_migrations
                Constants.DATABASE_VERSION = original_version
                Paths.DATABASE_FILE = original_path

    def test_database_migration_rolls_back_on_failure(
        self,
    ) -> None:
        from database.database import DatabaseManager
        from database.schema import DatabaseSchema
        from shared.constants import Constants

        original_migrations = DatabaseSchema.MIGRATIONS
        original_version = Constants.DATABASE_VERSION

        with TemporaryDirectory() as temp_dir:
            database_file = (
                Path(temp_dir) / "test_migration_rollback.db"
            )

            original_path = Paths.DATABASE_FILE

            Paths.DATABASE_FILE = database_file

            DatabaseSchema.MIGRATIONS = {
                2: (
                    """
                    ALTER TABLE download_packages
                    ADD COLUMN downloaded_at TEXT
                    """,
                    """
                    ALTER TABLE table_that_does_not_exist
                    ADD COLUMN invalid_column TEXT
                    """,
                ),
            }

            try:
                Constants.DATABASE_VERSION = 1

                database = DatabaseManager()
                database.connect()
                database.initialize()

                database.disconnect()

                Constants.DATABASE_VERSION = 2

                database = DatabaseManager()
                database.connect()

                with self.assertRaises(Exception):
                    database.initialize()

                database.disconnect()

                database = DatabaseManager()
                database.connect()

                columns = database.connection.execute(
                    """
                    PRAGMA table_info(download_packages)
                    """
                ).fetchall()

                version = database.connection.execute(
                    """
                    SELECT database_version
                    FROM system_info
                    WHERE id = 1
                    """
                ).fetchone()

                database.disconnect()

                column_names = [
                    column["name"]
                    for column in columns
                ]

                self.assertNotIn(
                    "downloaded_at",
                    column_names,
                )

                self.assertIsNotNone(version)
                self.assertEqual(
                    version["database_version"],
                    1,
                )

            finally:
                DatabaseSchema.MIGRATIONS = original_migrations
                Constants.DATABASE_VERSION = original_version
                Paths.DATABASE_FILE = original_path
if __name__ == "__main__":
    unittest.main()

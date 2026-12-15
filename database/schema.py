# SAT Downloader Pro
# database/schema.py

from __future__ import annotations


class DatabaseSchema:
    TABLES: tuple[str, ...] = (
        """
        CREATE TABLE IF NOT EXISTS system_info
        (
            id INTEGER PRIMARY KEY CHECK(id = 1),
            database_version INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        """,

        """
        CREATE TABLE IF NOT EXISTS download_requests
        (
            request_id TEXT PRIMARY KEY,
            request_type TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """,

        """
        CREATE TABLE IF NOT EXISTS download_packages
        (
            package_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(request_id)
                REFERENCES download_requests(request_id)
        );
        """,
    )

    MIGRATIONS: dict[int, tuple[str, ...]] = {
        2: (
            """
            ALTER TABLE download_packages
            ADD COLUMN downloaded_at TEXT
            """,
        ),
    }

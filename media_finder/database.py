"""SQLite persistence for photo metadata."""

import sqlite3
from pathlib import Path
from typing import Iterable

from .metadata import PhotoDetails


class MetadataDatabase:
    """Store one metadata row per absolute photo path."""

    def __init__(self, path: Path):
        self.path = Path(path).expanduser()
        self.connection = sqlite3.connect(str(self.path))
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS photo_metadata (
                path TEXT PRIMARY KEY,
                folder TEXT NOT NULL,
                date_taken TEXT,
                latitude REAL,
                longitude REAL,
                md5 TEXT NOT NULL
            )
            """
        )
        self.connection.commit()

    def __enter__(self) -> "MetadataDatabase":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.connection.close()

    def store(self, details: Iterable[PhotoDetails]) -> int:
        rows = [
            (
                str(item.path),
                str(item.path.parent),
                item.date_taken,
                item.latitude,
                item.longitude,
                item.md5,
            )
            for item in details
        ]
        with self.connection:
            self.connection.executemany(
                """
                INSERT INTO photo_metadata
                    (path, folder, date_taken, latitude, longitude, md5)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    folder = excluded.folder,
                    date_taken = excluded.date_taken,
                    latitude = excluded.latitude,
                    longitude = excluded.longitude,
                    md5 = excluded.md5
                """,
                rows,
            )
        return len(rows)

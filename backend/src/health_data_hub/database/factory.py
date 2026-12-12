from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote

from health_data_hub.database.base import HealthDataStore
from health_data_hub.database.postgres_store import PostgresHealthDataStore
from health_data_hub.database.sqlite_store import SQLiteHealthDataStore


def _sqlite_path_from_url(database_url: str) -> Path:
    if not database_url.startswith("sqlite:///"):
        raise ValueError("SQLite URLs must start with sqlite:///")
    raw_path = unquote(database_url[len("sqlite:///") :])
    if not raw_path:
        raise ValueError("SQLite database URL must include a file path")
    return Path(raw_path)


def create_store(
    database_url: str,
    *,
    append: bool = False,
    overwrite: bool = False,
) -> HealthDataStore:
    """Create the correct store implementation for a database URL."""

    if database_url.startswith("sqlite:///"):
        return SQLiteHealthDataStore(
            database_path=_sqlite_path_from_url(database_url),
            append=append,
            overwrite=overwrite,
        )
    if database_url.startswith(("postgresql://", "postgresql+psycopg://")):
        return PostgresHealthDataStore(database_url=database_url)
    raise ValueError(
        f"Unsupported database URL scheme: {database_url.split(':', 1)[0]}"
    )


__all__ = ["create_store"]

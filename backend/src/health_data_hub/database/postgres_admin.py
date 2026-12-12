"""Explicit PostgreSQL administration; never called by runtime store setup."""

from __future__ import annotations

import logging
from importlib import resources

from health_data_hub.database.postgres_store import _load_psycopg

LOGGER = logging.getLogger(__name__)

# Namespace int.from_bytes(b"HDH", "big"), operation 1 (schema management).
# Keep deploy/migrations/*.sql on the same transaction-level advisory lock.
SCHEMA_LOCK_KEY = (4736072, 1)


def initialize_postgres_schema(database_url: str) -> None:
    """Apply the packaged bootstrap SQL in a dedicated, serialized transaction.

    Stop runtime services and ingestion before calling this administrative operation.
    Targeted data migrations and role grants in deploy/migrations remain explicit,
    separate deployment steps.
    """

    if not database_url.startswith(("postgresql://", "postgres://", "postgresql+psycopg://")):
        raise ValueError("Schema initialization requires a PostgreSQL database URL.")
    database_url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    psycopg, _dict_row = _load_psycopg()
    schema_sql = (
        resources.files("health_data_hub.database.schema")
        .joinpath("postgres.sql")
        .read_text(encoding="utf-8")
    )
    LOGGER.info("Starting PostgreSQL schema initialization")
    with (
        psycopg.connect(
            database_url, autocommit=True, application_name="health-data-hub-schema"
        ) as connection,
        connection.transaction(),
        connection.cursor() as cursor,
    ):
        LOGGER.info("Waiting for PostgreSQL schema administration lock")
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", SCHEMA_LOCK_KEY)
        cursor.execute(schema_sql)
    # Transaction exit commits, or rolls back on failure, releasing the lock.
    LOGGER.info("PostgreSQL schema initialization completed")

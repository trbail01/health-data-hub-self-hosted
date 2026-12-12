from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Any, Protocol

import psycopg
from fastapi import Request
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from health_data_hub.api.settings import ApiSettings

DatabaseRow = dict[str, Any]


class DatabaseUnavailableError(RuntimeError):
    """Raised when PostgreSQL cannot serve an API request."""


class PoolProtocol(Protocol):
    def connection(self) -> AbstractContextManager[Connection[DatabaseRow]]: ...


def create_pool(settings: ApiSettings) -> ConnectionPool[Connection[DatabaseRow]]:
    """Create a closed pool configured for read-only API requests."""

    def configure(connection: Connection[DatabaseRow]) -> None:
        connection.execute(
            """
            SELECT set_config('default_transaction_read_only', 'on', false),
                   set_config('statement_timeout', %s, false)
            """,
            (str(settings.statement_timeout_ms),),
        )

    return ConnectionPool(
        conninfo=settings.database_url,
        min_size=settings.pool_min_size,
        max_size=settings.pool_max_size,
        timeout=settings.pool_timeout,
        open=False,
        kwargs={
            "application_name": "health-data-hub-api",
            "autocommit": True,
            "row_factory": dict_row,
        },
        check=ConnectionPool.check_connection,
        configure=configure,
    )


def create_sync_pool(settings: ApiSettings) -> ConnectionPool[Connection[DatabaseRow]]:
    """Create a transactional pool using the separately privileged sync role."""

    if settings.sync_database_url is None:
        raise ValueError("Workout synchronization database settings are not configured")

    def configure(connection: Connection[DatabaseRow]) -> None:
        connection.execute(
            "SELECT set_config('statement_timeout', %s, false)",
            (str(settings.statement_timeout_ms),),
        )

    return ConnectionPool(
        conninfo=settings.sync_database_url,
        min_size=settings.pool_min_size,
        max_size=settings.pool_max_size,
        timeout=settings.pool_timeout,
        open=False,
        kwargs={
            "application_name": "health-data-hub-workout-sync",
            # The route opens an explicit transaction for each complete batch.
            # Autocommit keeps the pool configure callback out of an implicit
            # transaction and prevents writes outside that explicit boundary.
            "autocommit": True,
            "row_factory": dict_row,
        },
        check=ConnectionPool.check_connection,
        configure=configure,
    )


def get_connection(request: Request) -> Iterator[Connection[DatabaseRow]]:
    pool: PoolProtocol = request.app.state.db_pool
    try:
        with pool.connection() as connection:
            yield connection
    except (psycopg.Error, PoolTimeout) as error:
        raise DatabaseUnavailableError("Database temporarily unavailable") from error


def get_sync_connection(request: Request) -> Iterator[Connection[DatabaseRow]]:
    pool: PoolProtocol | None = request.app.state.sync_db_pool
    if pool is None:
        raise DatabaseUnavailableError("Workout synchronization is not configured")
    try:
        with pool.connection() as connection:
            yield connection
    except (psycopg.Error, PoolTimeout) as error:
        raise DatabaseUnavailableError("Database temporarily unavailable") from error


def fetch_all(
    connection: Connection[DatabaseRow],
    query: str,
    parameters: Sequence[Any] | Mapping[str, Any] | None = None,
    *,
    prepare: bool | None = None,
) -> list[DatabaseRow]:
    try:
        with connection.cursor() as cursor:
            if prepare is None:
                cursor.execute(query, parameters)
            else:
                cursor.execute(query, parameters, prepare=prepare)
            return list(cursor.fetchall())
    except psycopg.Error as error:
        raise DatabaseUnavailableError("Database temporarily unavailable") from error


def fetch_one(
    connection: Connection[DatabaseRow],
    query: str,
    parameters: Sequence[Any] | Mapping[str, Any] | None = None,
) -> DatabaseRow | None:
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, parameters)
            return cursor.fetchone()
    except psycopg.Error as error:
        raise DatabaseUnavailableError("Database temporarily unavailable") from error


__all__ = [
    "DatabaseRow",
    "DatabaseUnavailableError",
    "PoolProtocol",
    "create_pool",
    "create_sync_pool",
    "fetch_all",
    "fetch_one",
    "get_connection",
    "get_sync_connection",
]

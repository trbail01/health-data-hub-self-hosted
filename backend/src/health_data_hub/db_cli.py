from __future__ import annotations

import argparse
import logging
import os

from health_data_hub.database.postgres_admin import initialize_postgres_schema

LOGGER = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Administer the Health Data Hub database.")
    commands = parser.add_subparsers(dest="command", required=True)
    initialize = commands.add_parser(
        "init",
        help="Explicitly apply the PostgreSQL bootstrap schema.",
        description=(
            "Apply the PostgreSQL bootstrap schema. Stop API, ingestion, and weather jobs "
            "first. Existing targeted deployment migrations remain separate steps."
        ),
    )
    initialize.add_argument(
        "--database-url",
        default=os.getenv("HEALTH_DATABASE_URL"),
        help="Administrative PostgreSQL URL (default: HEALTH_DATABASE_URL).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error("Set HEALTH_DATABASE_URL or supply --database-url.")
    if not args.database_url.startswith(("postgresql://", "postgres://", "postgresql+psycopg://")):
        parser.error("Schema initialization requires a PostgreSQL database URL.")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        initialize_postgres_schema(args.database_url)
    except Exception as error:  # noqa: BLE001
        # Database error details may contain connection credentials or row values.
        LOGGER.error(
            "PostgreSQL schema initialization failed (%s, SQLSTATE %s). "
            "Check administrator access and the PostgreSQL server log before retrying.",
            type(error).__name__,
            getattr(error, "sqlstate", None) or "unavailable",
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

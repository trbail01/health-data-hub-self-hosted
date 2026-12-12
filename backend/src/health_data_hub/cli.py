from __future__ import annotations

import argparse
import logging
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from health_data_hub.config import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_COMMIT_INTERVAL,
    DEFAULT_LOG_LEVEL,
    resolve_database_url,
)
from health_data_hub.database.factory import create_store
from health_data_hub.services.apple_health_importer import AppleHealthImporter

LOGGER = logging.getLogger(__name__)


def _redact_database_url(database_url: str) -> str:
    parts = urlsplit(database_url)
    if not parts.password:
        return database_url
    netloc = parts.hostname or ""
    if parts.username:
        netloc = f"{parts.username}:***@{netloc}"
    if parts.port:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Import an Apple Health export into SQLite or PostgreSQL."
    )
    parser.add_argument(
        "xml_file",
        type=Path,
        help="Path to the Apple Health export.xml file.",
    )
    parser.add_argument(
        "--database-url",
        help="Database URL such as sqlite:///apple_health.db or postgresql://localhost/health_data_hub.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--append",
        action="store_true",
        help="Append into an existing database using duplicate-safe hashes.",
    )
    mode.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace an existing SQLite database before importing.",
    )
    parser.add_argument(
        "--parse-routes",
        action="store_true",
        help="Parse linked GPX workout routes into route_points.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help="Number of records to batch before flushing.",
    )
    parser.add_argument(
        "--commit-interval",
        type=int,
        default=DEFAULT_COMMIT_INTERVAL,
        help="Number of processed items between commits.",
    )
    parser.add_argument(
        "--log-level",
        default=DEFAULT_LOG_LEVEL,
        help="Logging level.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(level=getattr(logging, args.log_level.upper(), logging.INFO))

    if not args.xml_file.is_file():
        parser.error(f"XML file not found: {args.xml_file}")

    database_url = resolve_database_url(args.database_url)
    if database_url.startswith("postgresql") and args.overwrite:
        parser.error("--overwrite is only supported for SQLite databases.")
    if args.batch_size <= 0:
        parser.error("--batch-size must be greater than zero.")
    if args.commit_interval <= 0:
        parser.error("--commit-interval must be greater than zero.")

    store = create_store(database_url, append=args.append, overwrite=args.overwrite)
    importer = AppleHealthImporter(
        store,
        batch_size=args.batch_size,
        commit_interval=args.commit_interval,
        parse_routes=args.parse_routes,
    )

    try:
        counts = importer.run(args.xml_file)
    except Exception as error:  # noqa: BLE001
        LOGGER.error(
            "Import failed for %s: %s",
            _redact_database_url(database_url),
            error,
        )
        return 1

    print(f"Imported {args.xml_file.resolve()}")
    print(f"Database: {_redact_database_url(database_url)}")
    for key in sorted(counts):
        print(f"{key:30s} {counts[key]:,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

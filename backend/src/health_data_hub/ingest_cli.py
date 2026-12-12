from __future__ import annotations

import argparse
import logging
import math
from datetime import datetime
from pathlib import Path

from health_data_hub.config import IngestConfig
from health_data_hub.database.factory import create_store
from health_data_hub.services.apple_health_ingestion import (
    AppleHealthIngestionService,
    DuplicateArchiveError,
)
from health_data_hub.weather_cli import run_weather_enrichment

LOGGER = logging.getLogger(__name__)


def build_parser(config: IngestConfig) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Safely ingest an Apple Health export.zip into Health Data Hub."
    )
    parser.add_argument("archive", type=Path, help="Path to the Apple Health export.zip.")
    parser.add_argument("--database-url", default=config.database_url)
    parser.add_argument("--import-root", type=Path, default=config.import_root)
    parser.add_argument("--batch-size", type=int, default=config.batch_size)
    parser.add_argument("--commit-interval", type=int, default=config.commit_interval)
    parser.add_argument(
        "--parse-routes",
        action=argparse.BooleanOptionalAction,
        default=config.parse_routes,
        help="Parse linked workout-route GPX files (default: enabled).",
    )
    parser.add_argument(
        "--enrich-weather",
        action=argparse.BooleanOptionalAction,
        default=config.weather_enrichment_enabled,
        help="Run nonfatal weather enrichment after a successful import (default: disabled).",
    )
    parser.add_argument("--weather-provider", default=config.weather_provider)
    parser.add_argument(
        "--weather-timeout-seconds",
        type=float,
        default=config.weather_timeout_seconds,
    )
    parser.add_argument("--log-level", default=config.log_level)
    return parser


def _configure_logging(import_root: Path, log_level: str) -> Path:
    log_directory = import_root / "logs"
    log_directory.mkdir(parents=True, exist_ok=True)
    try:
        log_directory.chmod(0o700)
    except OSError:
        pass
    timestamp = datetime.now().astimezone().strftime("%Y-%m-%d_%H%M%S_%f")
    log_path = log_directory / f"ingest-{timestamp}.log"
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(log_path, encoding="utf-8")],
        force=True,
    )
    try:
        log_path.chmod(0o600)
    except OSError:
        pass
    return log_path


def main(argv: list[str] | None = None) -> int:
    try:
        config = IngestConfig.from_env()
    except ValueError as error:
        print(f"Configuration error: {error}")
        return 2
    parser = build_parser(config)
    args = parser.parse_args(argv)
    if args.batch_size <= 0:
        parser.error("--batch-size must be greater than zero.")
    if args.commit_interval <= 0:
        parser.error("--commit-interval must be greater than zero.")
    if (
        not math.isfinite(args.weather_timeout_seconds)
        or args.weather_timeout_seconds <= 0
    ):
        parser.error("--weather-timeout-seconds must be greater than zero.")

    import_root = args.import_root.expanduser().resolve()
    log_path = _configure_logging(import_root, args.log_level)
    try:
        store = create_store(args.database_url, append=True)
        service = AppleHealthIngestionService(
            store,
            import_root,
            batch_size=args.batch_size,
            commit_interval=args.commit_interval,
            parse_routes=args.parse_routes,
        )
        result = service.ingest(args.archive)
    except DuplicateArchiveError as error:
        previous = error.previous
        print("This archive has already been successfully imported.")
        print()
        print(f"Import ID: {previous.import_id}")
        print(f"Imported: {previous.completed_at or previous.imported_at}")
        print(f"SHA256: {previous.file_sha256}")
        print(f"Log: {log_path.resolve()}")
        return 2
    except Exception as error:  # noqa: BLE001
        LOGGER.error("Ingestion failed: %s", error)
        print(f"Log: {log_path.resolve()}")
        return 1

    weather_summary = None
    weather_stage_failed = False
    if args.enrich_weather:
        try:
            weather_summary = run_weather_enrichment(
                args.database_url,
                provider_name=args.weather_provider,
                timeout_seconds=args.weather_timeout_seconds,
                import_id=result.import_id,
            )
        except Exception as error:  # noqa: BLE001
            weather_stage_failed = True
            LOGGER.warning(
                "Import %s succeeded, but weather enrichment could not start (%s)",
                result.import_id,
                type(error).__name__,
            )

    print(f"Import ID: {result.import_id}")
    print(f"SHA256: {result.file_sha256}")
    print(f"Archived: {result.archive_path.resolve()}")
    print(f"Log: {log_path.resolve()}")
    for key in sorted(result.counts):
        print(f"{key:30s} {result.counts[key]:,}")
    if weather_summary is not None:
        print(f"Weather considered: {weather_summary.considered}")
        print(f"Weather enriched: {weather_summary.enriched}")
        print(f"Weather skipped (no location): {weather_summary.skipped_no_location}")
        print(f"Weather skipped (no timestamp): {weather_summary.skipped_no_timestamp}")
        print(f"Weather write conflicts: {weather_summary.conflicts}")
        print(f"Weather failed: {weather_summary.failed}")
        if weather_summary.failed:
            print("Weather enrichment: partial failure; rerun with healthhub-enrich-weather")
    elif weather_stage_failed:
        print("Weather enrichment: failed; rerun with healthhub-enrich-weather")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

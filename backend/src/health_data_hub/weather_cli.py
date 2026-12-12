from __future__ import annotations

import argparse
import logging
import math
import traceback
from datetime import date
from pathlib import Path

from health_data_hub.api.running_analytics_webhook import (
    RunningAnalyticsEvent,
    RunningAnalyticsWebhook,
)
from health_data_hub.config import WeatherConfig, resolve_database_url
from health_data_hub.database.factory import create_store
from health_data_hub.weather import (
    WeatherEnrichmentService,
    WeatherEnrichmentSummary,
    create_weather_provider,
)

LOGGER = logging.getLogger(__name__)


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a date in YYYY-MM-DD format") from error


def _positive_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a positive integer") from error
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return parsed


def _positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a positive number") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError("expected a positive number")
    return parsed


def build_parser(config: WeatherConfig) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Enrich workout route locations with historical weather. "
            "Only workouts missing the selected provider are processed by default."
        )
    )
    parser.add_argument("--database-url", help="Defaults to HEALTH_DATABASE_URL.")
    parser.add_argument("--provider", default=config.provider)
    parser.add_argument(
        "--workout-id",
        action="append",
        type=_positive_integer,
        dest="workout_ids",
        help="Limit processing to this workout ID; repeat for multiple workouts.",
    )
    parser.add_argument("--start-date", type=_iso_date)
    parser.add_argument("--end-date", type=_iso_date)
    parser.add_argument("--limit", type=_positive_integer)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Refresh matching rows even when this provider already enriched them.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=_positive_float,
        default=config.timeout_seconds,
    )
    parser.add_argument("--log-level", default="INFO")
    return parser


def run_weather_enrichment(
    database_url: str,
    *,
    provider_name: str,
    timeout_seconds: float,
    workout_ids: list[int] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    import_id: int | str | None = None,
    force: bool = False,
    limit: int | None = None,
) -> WeatherEnrichmentSummary:
    """Run enrichment against a newly opened store."""

    store = create_store(database_url, append=True)
    try:
        store.initialize()
        # Finish storage setup before provider requests begin (SQLite provisions locally).
        store.commit()
        provider = create_weather_provider(
            provider_name,
            timeout_seconds=timeout_seconds,
        )
        return WeatherEnrichmentService(store, provider).run(
            workout_ids=workout_ids,
            start_date=start_date,
            end_date=end_date,
            import_id=import_id,
            force=force,
            limit=limit,
        )
    finally:
        store.close()


def _print_summary(summary: WeatherEnrichmentSummary) -> None:
    print(f"Considered: {summary.considered}")
    print(f"Enriched: {summary.enriched}")
    print(f"No location: {summary.skipped_no_location}")
    print(f"No timestamp: {summary.skipped_no_timestamp}")
    print(f"Write conflicts: {summary.conflicts}")
    print(f"Failed: {summary.failed}")
    print(f"Temporarily unavailable: {summary.unavailable}")
    print(f"Deferred because another enrichment is running: {summary.deferred_busy}")


def _notify_running_analytics(summary: WeatherEnrichmentSummary) -> bool:
    if summary.enriched < 1:
        return True
    try:
        notifier = RunningAnalyticsWebhook.from_environment()
    except ValueError as error:
        LOGGER.error(
            "Running analytics webhook notification is misconfigured (%s)",
            type(error).__name__,
        )
        return False
    if notifier is None:
        return True
    event = RunningAnalyticsEvent.create(
        change_type="upsert",
        changed_count=summary.enriched,
    )
    return notifier.deliver(event)


def main(argv: list[str] | None = None) -> int:
    try:
        config = WeatherConfig.from_env()
    except ValueError as error:
        print(f"Configuration error: {error}")
        return 2

    parser = build_parser(config)
    args = parser.parse_args(argv)
    if (
        args.start_date is not None
        and args.end_date is not None
        and args.start_date > args.end_date
    ):
        parser.error("--start-date cannot be later than --end-date")

    level = getattr(logging, args.log_level.upper(), None)
    if not isinstance(level, int):
        parser.error("--log-level must be a valid Python logging level")
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    try:
        summary = run_weather_enrichment(
            resolve_database_url(args.database_url),
            provider_name=args.provider,
            timeout_seconds=args.timeout_seconds,
            workout_ids=args.workout_ids,
            start_date=args.start_date,
            end_date=args.end_date,
            force=args.force,
            limit=args.limit,
        )
    except ValueError as error:
        parser.error(str(error))
    except Exception as error:  # noqa: BLE001
        safe_stack = " <- ".join(
            f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
            for frame in traceback.extract_tb(error.__traceback__)[-8:]
        )
        LOGGER.error(
            "Weather enrichment could not start error=%s stack=%s",
            type(error).__name__,
            safe_stack or "unavailable",
        )
        return 1

    _print_summary(summary)
    notification_succeeded = _notify_running_analytics(summary)
    return 1 if summary.failed or not notification_succeeded else 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["build_parser", "main", "run_weather_enrichment"]

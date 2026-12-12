from __future__ import annotations

import logging
import math
import traceback
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from health_data_hub.database.base import WeatherDataStore
from health_data_hub.weather.provider import (
    WeatherDataNotAvailableError,
    WeatherProvider,
    WeatherProviderError,
)

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True, frozen=True)
class WeatherEnrichmentSummary:
    """Outcome counts for an enrichment or backfill run."""

    considered: int = 0
    enriched: int = 0
    skipped_no_location: int = 0
    skipped_no_timestamp: int = 0
    conflicts: int = 0
    failed: int = 0
    unavailable: int = 0
    deferred_busy: int = 0


class WeatherEnrichmentService:
    """Enrich eligible workouts without coupling ingestion to a provider."""

    def __init__(
        self,
        store: WeatherDataStore,
        provider: WeatherProvider,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self.store = store
        self.provider = provider
        self.logger = logger or LOGGER

    def run(
        self,
        *,
        workout_ids: Sequence[int] | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        import_id: int | str | None = None,
        force: bool = False,
        limit: int | None = None,
    ) -> WeatherEnrichmentSummary:
        """Serialize provider calls across timer and event-driven processes."""

        if not self.store.try_acquire_weather_enrichment_lock(self.provider.name):
            self.logger.info(
                "Weather enrichment deferred provider=%s reason=already_running",
                self.provider.name,
            )
            return WeatherEnrichmentSummary(deferred_busy=1)
        try:
            return self._run_locked(
                workout_ids=workout_ids,
                start_date=start_date,
                end_date=end_date,
                import_id=import_id,
                force=force,
                limit=limit,
            )
        finally:
            self.store.release_weather_enrichment_lock(self.provider.name)

    def _run_locked(
        self,
        *,
        workout_ids: Sequence[int] | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        import_id: int | str | None = None,
        force: bool = False,
        limit: int | None = None,
    ) -> WeatherEnrichmentSummary:
        """Enrich matching workouts, isolating failures to individual rows."""

        candidates = list(
            self.store.list_weather_candidates(
                self.provider.name,
                workout_ids=workout_ids,
                start_date=start_date,
                end_date=end_date,
                import_id=import_id,
                missing_only=not force,
                limit=limit,
            )
        )
        # Candidate queries can open a read transaction. Release it before
        # performing potentially slow provider calls.
        self.store.commit()
        self.logger.info(
            "Weather enrichment started provider=%s candidates=%s force=%s",
            self.provider.name,
            len(candidates),
            force,
        )

        enriched = 0
        skipped_no_location = 0
        skipped_no_timestamp = 0
        conflicts = 0
        failed = 0
        unavailable = 0

        for candidate in candidates:
            if candidate.start_ts is None or isinstance(candidate.start_ts, bool):
                skipped_no_timestamp += 1
                self.logger.info(
                    "Weather enrichment skipped workout_id=%s provider=%s reason=no_timestamp",
                    candidate.workout_id,
                    self.provider.name,
                )
                continue
            if not _valid_coordinates(candidate.latitude, candidate.longitude):
                skipped_no_location += 1
                self.logger.info(
                    "Weather enrichment skipped workout_id=%s provider=%s reason=no_valid_location",
                    candidate.workout_id,
                    self.provider.name,
                )
                continue

            # Runtime validation above guarantees these conversions are safe
            # even if a dynamically typed store violates the model contract.
            assert candidate.latitude is not None
            assert candidate.longitude is not None
            latitude = float(candidate.latitude)
            longitude = float(candidate.longitude)

            try:
                workout_start = datetime.fromtimestamp(candidate.start_ts, tz=UTC)
            except (OverflowError, OSError, ValueError):
                skipped_no_timestamp += 1
                self.logger.info(
                    "Weather enrichment skipped workout_id=%s provider=%s reason=invalid_timestamp",
                    candidate.workout_id,
                    self.provider.name,
                )
                continue

            try:
                if candidate.end_ts is None:
                    # Legacy records without an end retain start-hour enrichment.
                    observation = self.provider.get_weather(latitude, longitude, workout_start)
                else:
                    workout_end = datetime.fromtimestamp(candidate.end_ts, tz=UTC)
                    observation = self.provider.get_weather(
                        latitude, longitude, workout_start, workout_end,
                    )
                if observation.provider != self.provider.name:
                    raise ValueError("Weather observation provider does not match provider")
                was_written = self.store.write_workout_weather(
                    candidate.workout_id,
                    latitude,
                    longitude,
                    observation,
                    force=force,
                )
                self.store.commit()
            except WeatherDataNotAvailableError as error:
                self.store.rollback()
                unavailable += 1
                self.logger.info(
                    "Weather enrichment deferred workout_id=%s provider=%s "
                    "reason=%s endpoint=%s retryable=%s",
                    candidate.workout_id,
                    self.provider.name,
                    error.reason,
                    error.endpoint or "none",
                    error.retryable,
                )
                continue
            except WeatherProviderError as error:
                self.store.rollback()
                failed += 1
                self.logger.warning(
                    "Weather enrichment failed workout_id=%s provider=%s error=%s "
                    "reason=%s endpoint=%s retryable=%s http_status=%s "
                    "timeout_seconds=%s",
                    candidate.workout_id,
                    self.provider.name,
                    type(error).__name__,
                    error.reason,
                    error.endpoint or "none",
                    error.retryable,
                    error.http_status if error.http_status is not None else "none",
                    (
                        f"{error.timeout_seconds:g}"
                        if error.timeout_seconds is not None
                        else "none"
                    ),
                )
                continue
            except Exception as error:  # noqa: BLE001 - isolate every candidate failure
                self.store.rollback()
                failed += 1
                safe_stack = " <- ".join(
                    f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
                    for frame in traceback.extract_tb(error.__traceback__)[-8:]
                )
                self.logger.error(
                    "Weather enrichment failed workout_id=%s provider=%s error=%s "
                    "reason=unexpected_exception stack=%s",
                    candidate.workout_id,
                    self.provider.name,
                    type(error).__name__,
                    safe_stack or "unavailable",
                )
                continue

            if was_written:
                enriched += 1
                self.logger.info(
                    "Weather enrichment stored workout_id=%s provider=%s force=%s",
                    candidate.workout_id,
                    self.provider.name,
                    force,
                )
            else:
                conflicts += 1
                self.logger.info(
                    "Weather enrichment skipped workout_id=%s provider=%s "
                    "reason=concurrent_conflict",
                    candidate.workout_id,
                    self.provider.name,
                )

        summary = WeatherEnrichmentSummary(
            considered=len(candidates),
            enriched=enriched,
            skipped_no_location=skipped_no_location,
            skipped_no_timestamp=skipped_no_timestamp,
            conflicts=conflicts,
            failed=failed,
            unavailable=unavailable,
        )
        self.logger.info(
            "Weather enrichment completed provider=%s considered=%s enriched=%s "
            "no_location=%s no_timestamp=%s conflicts=%s failed=%s unavailable=%s",
            self.provider.name,
            summary.considered,
            summary.enriched,
            summary.skipped_no_location,
            summary.skipped_no_timestamp,
            summary.conflicts,
            summary.failed,
            summary.unavailable,
        )
        return summary


def _valid_coordinates(latitude: float | None, longitude: float | None) -> bool:
    return bool(
        latitude is not None
        and longitude is not None
        and not isinstance(latitude, bool)
        and not isinstance(longitude, bool)
        and isinstance(latitude, (int, float))
        and isinstance(longitude, (int, float))
        and math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


__all__ = ["WeatherEnrichmentService", "WeatherEnrichmentSummary"]

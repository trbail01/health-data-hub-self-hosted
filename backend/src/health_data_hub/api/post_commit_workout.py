"""Post-commit weather enrichment and running-report notification coordination."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from health_data_hub.api.running_analytics_webhook import (
    RunningAnalyticsEvent,
    RunningAnalyticsWebhook,
)
from health_data_hub.api.settings import ApiSettings
from health_data_hub.weather import WeatherEnrichmentSummary
from health_data_hub.weather_cli import run_weather_enrichment

LOGGER = logging.getLogger(__name__)

WeatherEnricher = Callable[[Sequence[int]], WeatherEnrichmentSummary]


class PostCommitWorkoutProcessor:
    """Enrich committed running workouts before requesting an analytics refresh."""

    def __init__(
        self,
        *,
        weather_enricher: WeatherEnricher | None,
        running_webhook: RunningAnalyticsWebhook | None,
    ) -> None:
        self._weather_enricher = weather_enricher
        self._running_webhook = running_webhook

    @classmethod
    def from_settings(
        cls,
        settings: ApiSettings,
        *,
        running_webhook: RunningAnalyticsWebhook | None,
        weather_enricher: WeatherEnricher | None = None,
    ) -> PostCommitWorkoutProcessor:
        if weather_enricher is None and settings.weather_enrichment_enabled:
            if settings.sync_database_url is None:
                raise ValueError("Event-driven weather enrichment requires the sync database URL")
            sync_database_url = settings.sync_database_url

            def configured_enricher(workout_ids: Sequence[int]) -> WeatherEnrichmentSummary:
                return run_weather_enrichment(
                    sync_database_url,
                    provider_name=settings.weather_provider,
                    timeout_seconds=settings.weather_timeout_seconds,
                    workout_ids=list(workout_ids),
                )

            weather_enricher = configured_enricher
        return cls(
            weather_enricher=weather_enricher,
            running_webhook=running_webhook,
        )

    def run(
        self,
        workout_ids: Sequence[int],
        event: RunningAnalyticsEvent | None,
    ) -> None:
        """Run outside the import transaction and isolate every external failure."""

        unique_workout_ids = tuple(sorted(set(workout_ids)))
        weather_summary: WeatherEnrichmentSummary | None = None
        if self._weather_enricher is not None and unique_workout_ids:
            try:
                weather_summary = self._weather_enricher(unique_workout_ids)
            except Exception as error:  # noqa: BLE001 - the committed sync must remain successful
                LOGGER.error(
                    "Post-commit weather enrichment could not start for %s workout(s): %s",
                    len(unique_workout_ids),
                    type(error).__name__,
                )

        notification = event
        if (
            notification is None
            and weather_summary is not None
            and weather_summary.enriched > 0
        ):
            notification = RunningAnalyticsEvent.create(
                change_type="upsert",
                changed_count=weather_summary.enriched,
            )
        if self._running_webhook is not None and notification is not None:
            try:
                self._running_webhook.deliver(notification)
            except Exception as error:  # noqa: BLE001 - background failure is nonfatal
                LOGGER.error(
                    "Post-commit running analytics notification failed: %s",
                    type(error).__name__,
                )


__all__ = ["PostCommitWorkoutProcessor", "WeatherEnricher"]

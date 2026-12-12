from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol, Self, runtime_checkable

from health_data_hub.models.apple_health import (
    ActivitySummary,
    ClinicalRecord,
    CompletedImport,
    Correlation,
    ExportMetadata,
    HealthRecord,
    ImportDetails,
    RoutePoint,
    UnhandledElement,
    Workout,
)
from health_data_hub.models.weather import (
    WeatherEnrichmentCandidate,
    WeatherObservation,
)


@runtime_checkable
class WeatherDataStore(Protocol):
    """Persistence operations needed by weather enrichment services."""

    def try_acquire_weather_enrichment_lock(self, provider: str) -> bool: ...
    def release_weather_enrichment_lock(self, provider: str) -> None: ...

    def list_weather_candidates(
        self,
        provider: str,
        *,
        workout_ids: Sequence[int] | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        import_id: int | str | None = None,
        missing_only: bool = True,
        limit: int | None = None,
    ) -> list[WeatherEnrichmentCandidate]: ...

    def write_workout_weather(
        self,
        workout_id: int,
        latitude: float,
        longitude: float,
        observation: WeatherObservation,
        *,
        force: bool = False,
    ) -> bool: ...

    def commit(self) -> None: ...
    def rollback(self) -> None: ...


@runtime_checkable
class HealthDataStore(WeatherDataStore, Protocol):
    """Backend-neutral persistence contract for Apple Health imports."""

    def initialize(self) -> None:
        """Open runtime storage; PostgreSQL requires an administratively provisioned schema."""
        ...

    def begin_import(self, details: ImportDetails) -> int | str: ...
    def find_completed_import(self, file_sha256: str) -> CompletedImport | None: ...
    def write_export_metadata(self, import_id: int | str, metadata: ExportMetadata) -> int: ...
    def write_records(self, import_id: int | str, records: Sequence[HealthRecord]) -> int: ...
    def write_correlation(self, import_id: int | str, correlation: Correlation) -> int: ...
    def write_workout(self, import_id: int | str, workout: Workout) -> int: ...
    def write_activity_summary(self, import_id: int | str, summary: ActivitySummary) -> int: ...
    def write_clinical_record(self, import_id: int | str, record: ClinicalRecord) -> int: ...
    def write_unhandled_element(self, import_id: int | str, element: UnhandledElement) -> int: ...
    def write_route_points(self, route_hash: str, points: Sequence[RoutePoint]) -> int: ...
    def complete_import(
        self,
        import_id: int | str,
        export_date: str | None,
        counts: dict[str, int],
        *,
        completed_at: str | None = None,
        stored_path: str | None = None,
    ) -> None: ...
    def fail_import(
        self,
        import_id: int | str,
        error_text: str,
        *,
        completed_at: str | None = None,
        stored_path: str | None = None,
    ) -> None: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, exc_type: object, exc: object, tb: object) -> None: ...

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True, frozen=True)
class WeatherEnrichmentCandidate:
    """Workout and representative route location eligible for enrichment."""

    workout_id: int
    start_ts: int | None
    latitude: float | None
    longitude: float | None
    end_ts: int | None = None


@dataclass(slots=True, frozen=True)
class WeatherObservation:
    """Legacy start-hour weather plus optional, versioned duration estimates."""

    provider: str
    weather_timestamp: str
    weather_ts: int
    temperature: float | None
    temperature_unit: str | None
    apparent_temperature: float | None
    apparent_temperature_unit: str | None
    humidity: float | None
    humidity_unit: str | None
    wind_speed: float | None
    wind_speed_unit: str | None
    wind_direction: float | None
    wind_direction_unit: str | None
    wind_gusts: float | None
    wind_gusts_unit: str | None
    precipitation: float | None
    precipitation_unit: str | None
    weather_code: int | None
    provider_metadata: dict[str, object] = field(default_factory=dict)
    workout_summary: dict[str, object] = field(default_factory=dict)


__all__ = [
    "WeatherEnrichmentCandidate",
    "WeatherObservation",
]

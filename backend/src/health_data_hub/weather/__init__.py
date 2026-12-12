from __future__ import annotations

from health_data_hub.weather.open_meteo import OpenMeteoWeatherProvider
from health_data_hub.weather.provider import (
    WeatherDataNotAvailableError,
    WeatherProvider,
    WeatherProviderError,
)
from health_data_hub.weather.service import (
    WeatherEnrichmentService,
    WeatherEnrichmentSummary,
)


def create_weather_provider(
    name: str,
    *,
    timeout_seconds: float = 10.0,
) -> WeatherProvider:
    """Build a configured provider by its stable storage name."""

    normalized_name = name.strip().lower().replace("_", "-")
    if normalized_name in {"open-meteo", "openmeteo"}:
        return OpenMeteoWeatherProvider(timeout_seconds=timeout_seconds)
    raise ValueError(f"Unsupported weather provider: {name!r}")


__all__ = [
    "OpenMeteoWeatherProvider",
    "WeatherDataNotAvailableError",
    "WeatherEnrichmentService",
    "WeatherEnrichmentSummary",
    "WeatherProvider",
    "WeatherProviderError",
    "create_weather_provider",
]

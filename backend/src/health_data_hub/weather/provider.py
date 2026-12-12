from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from health_data_hub.models.weather import WeatherObservation


class WeatherProviderError(RuntimeError):
    """A safe-to-report failure while retrieving or normalizing weather data."""

    def __init__(
        self,
        message: str,
        *,
        reason: str = "provider_error",
        endpoint: str | None = None,
        retryable: bool = True,
        http_status: int | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.endpoint = endpoint
        self.retryable = retryable
        self.http_status = http_status
        self.timeout_seconds = timeout_seconds


class WeatherDataNotAvailableError(WeatherProviderError):
    """The requested workout hour is valid but should be retried later."""

    def __init__(self, message: str, *, endpoint: str | None = None) -> None:
        super().__init__(
            message,
            reason="data_not_available",
            endpoint=endpoint,
            retryable=True,
        )


@runtime_checkable
class WeatherProvider(Protocol):
    """Weather for a route point, with duration summaries when an end is known."""

    @property
    def name(self) -> str: ...

    def get_weather(
        self,
        latitude: float,
        longitude: float,
        workout_start: datetime,
        workout_end: datetime | None = None,
    ) -> WeatherObservation: ...


__all__ = ["WeatherDataNotAvailableError", "WeatherProvider", "WeatherProviderError"]

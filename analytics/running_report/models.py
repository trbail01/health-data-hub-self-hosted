"""Shared report data structures and configuration constants."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

DEFAULT_ENDPOINT = "/v1/workouts/running"
DEFAULT_VO2_ENDPOINT = "/v1/records"
DEFAULT_VO2_LIMIT = 1000
DEFAULT_VO2_LOOKBACK_MONTHS = 6
DEFAULT_OUTPUT = "build/running-stats/index.html"
DEFAULT_LIMIT = 500
WORKOUT_REQUEST_LIMIT = 100
DEFAULT_RECENT_COUNT = 10
DEFAULT_PERIOD_GAP_DAYS = 30
# Preserve existing installations; portable deployments explicitly select their timezone.
WEATHER_DISPLAY_TIMEZONE = ZoneInfo(os.environ.get("RUN_REPORT_TIMEZONE", "America/Chicago"))

WMO_WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snowfall",
    73: "Moderate snowfall",
    75: "Heavy snowfall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


class ReportError(RuntimeError):
    """An expected input, API, or report-generation error."""


@dataclass(frozen=True)
class WeatherMeasurement:
    value: float | None
    unit: str
    source: str


@dataclass(frozen=True)
class WorkoutWeather:
    temperature: WeatherMeasurement
    humidity: WeatherMeasurement
    apparent_temperature: WeatherMeasurement
    wind_speed: WeatherMeasurement
    wind_direction: WeatherMeasurement
    wind_gusts: WeatherMeasurement
    precipitation: WeatherMeasurement
    code: int | None
    code_source: str
    provider: str
    timestamp: str
    duration_summary: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RunningDynamics:
    average_running_speed: float | None
    running_speed_unit: str
    average_running_power: float | None
    minimum_running_power: float | None
    maximum_running_power: float | None
    running_power_unit: str
    average_cadence: float | None
    cadence_unit: str
    average_stride_length: float | None
    stride_length_unit: str
    average_ground_contact_time: float | None
    ground_contact_time_unit: str
    average_vertical_oscillation: float | None
    vertical_oscillation_unit: str


@dataclass(frozen=True)
class Run:
    workout_id: str
    local_date: date
    start_date: str
    duration_min: float
    distance_mi: float
    active_energy: float | None
    average_heart_rate: float | None
    maximum_heart_rate: float | None
    dynamics: RunningDynamics
    weather: WorkoutWeather
    first_5k_elapsed_seconds: float | None = None
    first_10k_elapsed_seconds: float | None = None

    @property
    def pace_min_per_mile(self) -> float:
        return self.duration_min / self.distance_mi

    @property
    def sort_key(self) -> tuple[date, str, str]:
        return (self.local_date, self.start_date, self.workout_id)


@dataclass(frozen=True)
class VO2Measurement:
    record_key: str
    local_date: date
    measured_at: datetime
    value: float
    unit: str

    @property
    def sort_key(self) -> tuple[datetime, str]:
        return (self.measured_at, self.record_key)

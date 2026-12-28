"""Input parsing and normalization for workouts and VO2 measurements."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timezone
from typing import Any

from .models import (
    ReportError,
    Run,
    RunningDynamics,
    VO2Measurement,
    WeatherMeasurement,
    WorkoutWeather,
)


def _finite_number(
    record: Mapping[str, Any], key: str, *, required: bool = False
) -> float | None:
    value = record.get(key)
    if value is None or value == "":
        if required:
            raise ReportError(f"Workout is missing required field {key!r}.")
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ReportError(f"Workout field {key!r} is not numeric: {value!r}.") from exc
    if not math.isfinite(number):
        if required:
            raise ReportError(f"Workout field {key!r} must be finite.")
        return None
    return number


def _parse_date(value: Any) -> date:
    if not isinstance(value, str) or not value.strip():
        raise ReportError("Workout is missing required field 'local_date'.")
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError as exc:
        raise ReportError(f"Invalid local_date value: {value!r}.") from exc


def _normalize_timestamp_text(value: str) -> str:
    """Normalize Apple's spaced compact offset for Python 3.10 ISO parsing."""
    normalized = re.sub(r"\s*([+-]\d{2})(\d{2})$", r"\1:\2", value.strip())
    return re.sub(r"\s+([+-]\d{2}:\d{2})$", r"\1", normalized)


def _parse_api_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = _normalize_timestamp_text(value)
    if candidate.endswith("Z"):
        candidate = f"{candidate[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_aware_api_datetime(value: Any) -> datetime | None:
    """Parse an API timestamp only when it identifies an absolute instant."""
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = _normalize_timestamp_text(value)
    if candidate.endswith("Z"):
        candidate = f"{candidate[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _optional_finite_value(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def normalize_vo2_measurements(
    records: Iterable[Any],
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[VO2Measurement]:
    measurements: list[VO2Measurement] = []
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            continue

        value = _optional_finite_value(record.get("value_numeric"))
        if value is None:
            continue

        parsed_start = _parse_api_datetime(record.get("start_date"))
        start_ts = _optional_finite_value(record.get("start_ts"))
        timestamp_start: datetime | None = None
        if start_ts is not None:
            try:
                timestamp_start = datetime.fromtimestamp(start_ts, timezone.utc)
            except (OSError, OverflowError, ValueError):
                timestamp_start = None

        local_date: date | None = None
        local_date_value = record.get("local_date")
        if isinstance(local_date_value, str) and local_date_value.strip():
            try:
                local_date = date.fromisoformat(local_date_value.strip()[:10])
            except ValueError:
                local_date = None
        if local_date is None and parsed_start is not None:
            local_date = parsed_start.date()
        if local_date is None and timestamp_start is not None:
            local_date = timestamp_start.date()
        if local_date is None:
            continue
        if start_date is not None and local_date < start_date:
            continue
        if end_date is not None and local_date > end_date:
            continue

        measured_at = timestamp_start or parsed_start
        if measured_at is None:
            measured_at = datetime.combine(local_date, time.min, tzinfo=timezone.utc)
        measurements.append(
            VO2Measurement(
                record_key=str(record.get("id", index)),
                local_date=local_date,
                measured_at=measured_at,
                value=value,
                unit=str(record.get("unit") or "").strip(),
            )
        )

    return sorted(measurements, key=lambda measurement: measurement.sort_key)


def _optional_text(record: Mapping[str, Any], key: str) -> str:
    value = record.get(key)
    return "" if value is None else str(value).strip()


def _weather_measurement_from_record(
    record: Mapping[str, Any], field: str
) -> WeatherMeasurement:
    return WeatherMeasurement(
        value=_optional_finite_value(record.get(field)),
        unit=_optional_text(record, f"{field}_unit"),
        source=_optional_text(record, f"{field}_source"),
    )


def _weather_from_record(record: Mapping[str, Any]) -> WorkoutWeather:
    code_value = _optional_finite_value(record.get("weather_code"))
    code = int(code_value) if code_value is not None and code_value.is_integer() else None
    summary = record.get("weather_workout_summary")
    return WorkoutWeather(
        temperature=_weather_measurement_from_record(record, "weather_temperature"),
        humidity=_weather_measurement_from_record(record, "weather_humidity"),
        apparent_temperature=_weather_measurement_from_record(
            record, "weather_apparent_temperature"
        ),
        wind_speed=_weather_measurement_from_record(record, "weather_wind_speed"),
        wind_direction=_weather_measurement_from_record(
            record, "weather_wind_direction"
        ),
        wind_gusts=_weather_measurement_from_record(record, "weather_wind_gusts"),
        precipitation=_weather_measurement_from_record(
            record, "weather_precipitation"
        ),
        code=code,
        code_source=_optional_text(record, "weather_code_source"),
        provider=_optional_text(record, "weather_provider"),
        timestamp=_optional_text(record, "weather_timestamp"),
        duration_summary=summary if isinstance(summary, dict) and summary.get("version") == 1 else {},
    )


def _running_dynamics_from_record(record: Mapping[str, Any]) -> RunningDynamics:
    return RunningDynamics(
        average_running_speed=_finite_number(record, "average_running_speed"),
        running_speed_unit=_optional_text(record, "running_speed_unit"),
        average_running_power=_finite_number(record, "average_running_power"),
        minimum_running_power=_finite_number(record, "minimum_running_power"),
        maximum_running_power=_finite_number(record, "maximum_running_power"),
        running_power_unit=_optional_text(record, "running_power_unit"),
        average_cadence=_finite_number(record, "average_cadence"),
        cadence_unit=_optional_text(record, "cadence_unit"),
        average_stride_length=_finite_number(record, "average_stride_length"),
        stride_length_unit=_optional_text(record, "stride_length_unit"),
        average_ground_contact_time=_finite_number(
            record, "average_ground_contact_time"
        ),
        ground_contact_time_unit=_optional_text(record, "ground_contact_time_unit"),
        average_vertical_oscillation=_finite_number(
            record, "average_vertical_oscillation"
        ),
        vertical_oscillation_unit=_optional_text(
            record, "vertical_oscillation_unit"
        ),
    )


def _first_distance_elapsed_seconds(record: Mapping[str, Any], kilometers: int) -> float | None:
    """Accept the backend's elapsed distance result; never infer one from totals."""
    result = record.get(f"first_{kilometers}k")
    if not isinstance(result, Mapping):
        return None
    if (
        result.get("distance_m") != kilometers * 1000
        or result.get("time_basis") != "elapsed"
        or result.get("method") != "distance_samples"
        or result.get("estimated") is not True
    ):
        return None
    seconds = result.get("elapsed_seconds")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return None
    try:
        seconds = float(seconds)
    except OverflowError:
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def normalize_runs(records: Iterable[Mapping[str, Any]], *, missing_distance: list[date] | None = None) -> list[Run]:
    runs: list[Run] = []
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise ReportError(f"Workout at index {index} is not a JSON object.")

        duration = _finite_number(record, "duration", required=True)
        if missing_distance is not None and record.get("distance") in (None, ""):
            if duration is None or duration <= 0:
                raise ReportError("Workout without distance must still have positive duration.")
            if str(record.get("duration_unit", "min")).strip().lower() not in {"min", "minute", "minutes"}:
                raise ReportError("Workout without distance uses unsupported duration unit.")
            missing_distance.append(_parse_date(record.get("local_date")))
            continue
        distance = _finite_number(record, "distance", required=True)
        assert duration is not None and distance is not None
        if duration <= 0 or distance <= 0:
            raise ReportError(
                f"Workout at index {index} must have positive duration and distance."
            )

        duration_unit = str(record.get("duration_unit", "min")).strip().lower()
        distance_unit = str(record.get("distance_unit", "mi")).strip().lower()
        if duration_unit not in {"min", "minute", "minutes"}:
            raise ReportError(
                f"Workout at index {index} uses unsupported duration unit "
                f"{duration_unit!r}; expected minutes."
            )
        if distance_unit not in {"mi", "mile", "miles"}:
            raise ReportError(
                f"Workout at index {index} uses unsupported distance unit "
                f"{distance_unit!r}; expected miles."
            )

        runs.append(
            Run(
                workout_id=str(record.get("workout_id", index)),
                local_date=_parse_date(record.get("local_date")),
                start_date=str(record.get("start_date", "")),
                duration_min=duration,
                distance_mi=distance,
                active_energy=_finite_number(record, "active_energy"),
                average_heart_rate=_finite_number(record, "average_heart_rate"),
                maximum_heart_rate=_finite_number(record, "maximum_heart_rate"),
                dynamics=_running_dynamics_from_record(record),
                weather=_weather_from_record(record),
                first_5k_elapsed_seconds=_first_distance_elapsed_seconds(record, 5),
                first_10k_elapsed_seconds=_first_distance_elapsed_seconds(record, 10),
            )
        )

    if not runs and not missing_distance:
        raise ReportError("The workout response contained no running workouts.")
    return sorted(runs, key=lambda run: run.sort_key)

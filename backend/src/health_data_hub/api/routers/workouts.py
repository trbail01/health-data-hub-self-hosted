from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from psycopg import Connection

from health_data_hub.api.database import DatabaseRow, fetch_all, get_connection
from health_data_hub.api.first_five_k import load_first_distance_efforts
from health_data_hub.api.models import RunningWorkout

router = APIRouter(tags=["workouts"])

APPLE_WEATHER_SOURCE = "apple-health"
_MEASUREMENT_PATTERN = re.compile(r"^\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))(?:\s+(.+?))?\s*$")


def _parse_apple_measurement(
    raw_value: object,
) -> tuple[float | None, str | None]:
    """Parse legacy strings or structured iOS weather quantities."""

    if isinstance(raw_value, Mapping):
        raw_number = raw_value.get("value")
        raw_unit = raw_value.get("unit")
        if isinstance(raw_number, bool) or not isinstance(raw_number, (int, float)):
            return None, None
        value = float(raw_number)
        unit = raw_unit.strip() if isinstance(raw_unit, str) and raw_unit.strip() else None
    elif isinstance(raw_value, str):
        match = _MEASUREMENT_PATTERN.fullmatch(raw_value)
        if match is None:
            return None, None
        value = float(match.group(1))
        raw_unit = match.group(2)
        unit = raw_unit.strip() if raw_unit else None
    else:
        return None, None
    if not math.isfinite(value):
        return None, None
    return value, unit


def _normalize_running_units(row: dict[str, Any]) -> dict[str, Any]:
    """Return stable US customary units regardless of ingestion source."""

    conversions = {
        "duration": {
            "s": (1.0 / 60.0, "min"),
            "sec": (1.0 / 60.0, "min"),
            "seconds": (1.0 / 60.0, "min"),
            "h": (60.0, "min"),
            "hr": (60.0, "min"),
        },
        "distance": {
            "m": (1.0 / 1609.344, "mi"),
            "meter": (1.0 / 1609.344, "mi"),
            "meters": (1.0 / 1609.344, "mi"),
            "km": (0.621371192237334, "mi"),
        },
        "active_energy": {
            "kcal": (1.0, "Cal"),
            "cal": (1.0, "Cal"),
            "calorie": (1.0, "Cal"),
            "kj": (1.0 / 4.184, "Cal"),
        },
        "average_running_speed": {
            "m/s": (2.2369362920544, "mi/hr"),
            "km/h": (0.621371192237334, "mi/hr"),
            "km/hr": (0.621371192237334, "mi/hr"),
            "mph": (1.0, "mi/hr"),
        },
    }
    unit_fields = {
        "duration": "duration_unit",
        "distance": "distance_unit",
        "active_energy": "active_energy_unit",
        "average_running_speed": "running_speed_unit",
    }
    for value_field, unit_conversions in conversions.items():
        value = row.get(value_field)
        unit_field = unit_fields[value_field]
        unit = row.get(unit_field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if not isinstance(unit, str):
            continue
        conversion = unit_conversions.get(unit.strip().lower())
        if conversion is None:
            continue
        factor, normalized_unit = conversion
        row[value_field] = float(value) * factor
        row[unit_field] = normalized_unit
    return row


def _normalize_workout_weather(row: Mapping[str, Any]) -> dict[str, Any]:
    """Apply per-field Apple-first precedence to one running-workout row."""

    normalized = _normalize_running_units(dict(row))
    provider = row.get("external_weather_provider")

    apple_temperature, apple_temperature_unit = _parse_apple_measurement(
        row.get("apple_weather_temperature_raw")
    )
    external_temperature = row.get("external_weather_temperature")
    if apple_temperature is not None:
        normalized["weather_temperature"] = apple_temperature
        normalized["weather_temperature_unit"] = apple_temperature_unit
        normalized["weather_temperature_source"] = APPLE_WEATHER_SOURCE
    else:
        normalized["weather_temperature"] = external_temperature
        normalized["weather_temperature_unit"] = row.get("external_weather_temperature_unit")
        normalized["weather_temperature_source"] = (
            provider if external_temperature is not None else None
        )

    apple_humidity, apple_humidity_unit = _parse_apple_measurement(
        row.get("apple_weather_humidity_raw")
    )
    if apple_humidity is not None and apple_humidity > 100 and apple_humidity <= 10_000:
        apple_humidity *= 0.01
    external_humidity = row.get("external_weather_humidity")
    if apple_humidity is not None:
        normalized["weather_humidity"] = apple_humidity
        normalized["weather_humidity_unit"] = apple_humidity_unit
        normalized["weather_humidity_source"] = APPLE_WEATHER_SOURCE
    else:
        normalized["weather_humidity"] = external_humidity
        normalized["weather_humidity_unit"] = row.get("external_weather_humidity_unit")
        normalized["weather_humidity_source"] = provider if external_humidity is not None else None

    external_fields = {
        "apparent_temperature": "external_weather_apparent_temperature",
        "wind_speed": "external_weather_wind_speed",
        "wind_direction": "external_weather_wind_direction",
        "wind_gusts": "external_weather_wind_gusts",
        "precipitation": "external_weather_precipitation",
    }
    for public_name, external_name in external_fields.items():
        value = row.get(external_name)
        normalized[f"weather_{public_name}"] = value
        normalized[f"weather_{public_name}_unit"] = row.get(f"{external_name}_unit")
        normalized[f"weather_{public_name}_source"] = provider if value is not None else None

    weather_code = row.get("external_weather_code")
    normalized["weather_code"] = weather_code
    normalized["weather_code_source"] = provider if weather_code is not None else None
    normalized["weather_provider"] = provider
    normalized["weather_timestamp"] = row.get("external_weather_timestamp")
    summary = row.get("external_weather_workout_summary") or {}
    # Keep route coordinates private, as with the existing weather observation.
    normalized["weather_workout_summary"] = {
        key: value for key, value in summary.items() if key not in {"latitude", "longitude"}
    }
    return normalized


@router.get("/workouts/running", response_model=list[RunningWorkout])
def list_running_workouts(
    request: Request,
    connection: Annotated[Connection[DatabaseRow], Depends(get_connection)],
    start_date: date | None = None,
    end_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[RunningWorkout]:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date cannot be later than end_date",
        )

    conditions: list[str] = []
    parameters: list[Any] = []
    if start_date is not None:
        conditions.append("r.local_date >= %s")
        parameters.append(start_date)
    if end_date is not None:
        conditions.append("r.local_date <= %s")
        parameters.append(end_date)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    parameters.append(limit)
    parameters.append(request.app.state.settings.weather_provider)

    rows = fetch_all(
        connection,
        f"""
        WITH selected_workouts AS MATERIALIZED (
            SELECT r.*,
                   w.start_ts AS workout_start_ts,
                   w.end_ts AS workout_end_ts,
                   w.metadata_json AS workout_metadata_json,
                   CASE
                       WHEN r.duration IS NULL OR r.duration <= 0 THEN NULL
                       WHEN LOWER(BTRIM(r.duration_unit)) IN
                            ('min', 'mins', 'minute', 'minutes') THEN r.duration
                       WHEN LOWER(BTRIM(r.duration_unit)) IN
                            ('s', 'sec', 'secs', 'second', 'seconds') THEN r.duration / 60.0
                       WHEN LOWER(BTRIM(r.duration_unit)) IN
                            ('h', 'hr', 'hrs', 'hour', 'hours') THEN r.duration * 60.0
                       WHEN w.start_ts IS NOT NULL
                        AND w.end_ts IS NOT NULL
                        AND w.end_ts > w.start_ts
                           THEN (w.end_ts - w.start_ts) / 60.0
                       ELSE NULL
                   END AS duration_minutes
            FROM public.running_workout_summary AS r
            JOIN public.workouts AS w ON w.id = r.workout_id
            {where_clause}
            ORDER BY r.local_date DESC NULLS LAST, r.workout_id DESC
            LIMIT %s
        )
        SELECT r.workout_id,
               r.start_date,
               r.local_date,
               r.duration,
               r.duration_unit,
               r.distance,
               r.distance_unit,
               r.active_energy,
               r.active_energy_unit,
               r.average_heart_rate,
               r.maximum_heart_rate,
               COALESCE(r.average_running_speed, raw.average_running_speed)
                   AS average_running_speed,
               CASE
                   WHEN r.average_running_speed IS NOT NULL THEN r.running_speed_unit
                   ELSE raw.running_speed_unit
               END AS running_speed_unit,
               r.average_running_power,
               r.minimum_running_power,
               r.maximum_running_power,
               r.running_power_unit,
               raw.total_steps / NULLIF(r.duration_minutes, 0) AS average_cadence,
               CASE
                   WHEN raw.total_steps IS NOT NULL AND r.duration_minutes > 0
                       THEN 'steps/min'
                   ELSE NULL
               END AS cadence_unit,
               COALESCE(r.average_stride_length, raw.average_stride_length)
                   AS average_stride_length,
               CASE
                   WHEN r.average_stride_length IS NOT NULL THEN r.stride_length_unit
                   ELSE raw.stride_length_unit
               END AS stride_length_unit,
               COALESCE(
                   r.average_ground_contact_time,
                   raw.average_ground_contact_time
               ) AS average_ground_contact_time,
               CASE
                   WHEN r.average_ground_contact_time IS NOT NULL
                       THEN r.ground_contact_time_unit
                   ELSE raw.ground_contact_time_unit
               END AS ground_contact_time_unit,
               COALESCE(r.average_vertical_oscillation, raw.average_vertical_oscillation)
                   AS average_vertical_oscillation,
               CASE
                   WHEN r.average_vertical_oscillation IS NOT NULL
                       THEN r.vertical_oscillation_unit
                   ELSE raw.vertical_oscillation_unit
               END AS vertical_oscillation_unit,
               r.workout_metadata_json -> 'HKWeatherTemperature'
                   AS apple_weather_temperature_raw,
               r.workout_metadata_json -> 'HKWeatherHumidity'
                   AS apple_weather_humidity_raw,
               ww.provider AS external_weather_provider,
               ww.weather_timestamp AS external_weather_timestamp,
               ww.temperature AS external_weather_temperature,
               ww.temperature_unit AS external_weather_temperature_unit,
               ww.apparent_temperature AS external_weather_apparent_temperature,
               ww.apparent_temperature_unit AS external_weather_apparent_temperature_unit,
               ww.humidity AS external_weather_humidity,
               ww.humidity_unit AS external_weather_humidity_unit,
               ww.wind_speed AS external_weather_wind_speed,
               ww.wind_speed_unit AS external_weather_wind_speed_unit,
               ww.wind_direction AS external_weather_wind_direction,
               ww.wind_direction_unit AS external_weather_wind_direction_unit,
               ww.wind_gusts AS external_weather_wind_gusts,
               ww.wind_gusts_unit AS external_weather_wind_gusts_unit,
               ww.precipitation AS external_weather_precipitation,
               ww.precipitation_unit AS external_weather_precipitation_unit,
               ww.weather_code AS external_weather_code,
               ww.workout_summary_json AS external_weather_workout_summary
        FROM selected_workouts AS r
        LEFT JOIN LATERAL (
            SELECT SUM(sample.value_numeric) FILTER (
                       WHERE rt.short_name = 'step_count'
                   ) AS total_steps,
                   AVG(sample.value_numeric) FILTER (
                       WHERE rt.short_name = 'running_speed'
                   ) AS average_running_speed,
                   MAX(sample.unit) FILTER (
                       WHERE rt.short_name = 'running_speed'
                   ) AS running_speed_unit,
                   AVG(sample.value_numeric) FILTER (
                       WHERE rt.short_name = 'running_stride_length'
                   ) AS average_stride_length,
                   MAX(sample.unit) FILTER (
                       WHERE rt.short_name = 'running_stride_length'
                   ) AS stride_length_unit,
                   AVG(sample.value_numeric) FILTER (
                       WHERE rt.short_name = 'running_ground_contact_time'
                   ) AS average_ground_contact_time,
                   MAX(sample.unit) FILTER (
                       WHERE rt.short_name = 'running_ground_contact_time'
                   ) AS ground_contact_time_unit,
                   AVG(sample.value_numeric) FILTER (
                       WHERE rt.short_name = 'running_vertical_oscillation'
                   ) AS average_vertical_oscillation,
                   MAX(sample.unit) FILTER (
                       WHERE rt.short_name = 'running_vertical_oscillation'
                   ) AS vertical_oscillation_unit
            FROM public.records AS sample
            JOIN public.record_types AS rt ON rt.id = sample.type_id
            WHERE r.local_date IS NOT NULL
              AND r.workout_start_ts IS NOT NULL
              AND r.workout_end_ts IS NOT NULL
              AND sample.local_date BETWEEN r.local_date - 1 AND r.local_date + 1
              AND sample.value_numeric IS NOT NULL
              AND sample.start_ts < r.workout_end_ts
              AND COALESCE(sample.end_ts, sample.start_ts) > r.workout_start_ts
              AND rt.short_name IN (
                  'step_count',
                  'running_speed',
                  'running_stride_length',
                  'running_ground_contact_time',
                  'running_vertical_oscillation'
              )
        ) AS raw ON TRUE
        LEFT JOIN public.workout_weather AS ww
          ON ww.workout_id = r.workout_id
         AND ww.provider = %s
        ORDER BY r.local_date DESC NULLS LAST, r.workout_id DESC
        """,
        parameters,
    )
    normalized = [_normalize_workout_weather(row) for row in rows]
    distance_efforts = load_first_distance_efforts(connection, normalized)
    return [
        RunningWorkout.model_validate({**row, **distance_efforts.get(row["workout_id"], {})})
        for row in normalized
    ]


__all__ = ["router"]

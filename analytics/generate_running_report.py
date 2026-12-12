#!/usr/bin/env python3
"""Compatibility facade for the modular running report generator."""

from __future__ import annotations

from datetime import date
from typing import Sequence

import requests

from running_report import (
    DEFAULT_ENDPOINT,
    DEFAULT_LIMIT,
    DEFAULT_OUTPUT,
    DEFAULT_PERIOD_GAP_DAYS,
    DEFAULT_RECENT_COUNT,
    DEFAULT_VO2_ENDPOINT,
    DEFAULT_VO2_LIMIT,
    DEFAULT_VO2_LOOKBACK_MONTHS,
    WEATHER_DISPLAY_TIMEZONE,
    WMO_WEATHER_CODES,
    ReportError,
    Run,
    RunningDynamics,
    VO2Measurement,
    WeatherMeasurement,
    WorkoutWeather,
    _api_url,
    _finite_number,
    _format_vo2_value,
    _heart_rate,
    _monthly_ranges,
    _optional_finite_value,
    _optional_text,
    _parse_api_datetime,
    _parse_aware_api_datetime,
    _parse_date,
    _percentile,
    _request_json,
    _sort_and_deduplicate_workouts,
    _svg_pace_chart,
    _svg_vo2_chart,
    _svg_weekly_chart,
    _uses_open_meteo,
    _vo2_section,
    _vo2_value_with_unit,
    _weather_condition,
    _weather_detail,
    _weather_details,
    _weather_from_record,
    _weather_measurement,
    _weather_measurement_from_record,
    _weather_source_label,
    _weather_source_markup,
    _weather_timestamp,
    _weather_wind_direction,
    _weekly_mileage,
    aggregate_pace,
    average_available,
    build_parser,
    build_report,
    compass_direction,
    extract_records,
    fetch_vo2_records,
    fetch_workouts,
    format_date,
    format_duration,
    format_pace,
    format_start_time,
    format_total_time,
    iso_date,
    load_env_file,
    load_json_file,
    normalize_runs,
    normalize_vo2_measurements,
    parse_boolean_setting,
    positive_integer,
    resolve_tls_verify,
    select_report_period,
    streak_details,
    streaks,
    subtract_calendar_months,
    write_atomic,
)
from running_report.cli import main as _main


def main(
    argv: Sequence[str] | None = None, *, report_date: date | None = None
) -> int:
    """Run the package CLI while preserving facade-level dependency patching."""
    return _main(
        argv,
        report_date=report_date,
        fetch_workouts_fn=fetch_workouts,
        fetch_vo2_records_fn=fetch_vo2_records,
    )


if __name__ == "__main__":
    raise SystemExit(main())

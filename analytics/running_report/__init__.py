"""Running-report package public API."""

from .api import (
    _api_url,
    _monthly_ranges,
    _request_json,
    _sort_and_deduplicate_workouts,
    extract_records,
    fetch_vo2_records,
    fetch_workouts,
    load_json_file,
)
from .cli import build_parser, iso_date, main, positive_integer, write_atomic
from .environment import load_env_file, parse_boolean_setting, resolve_tls_verify
from .metrics import (
    aggregate_pace,
    average_available,
    format_date,
    format_duration,
    format_pace,
    format_start_time,
    format_total_time,
    select_report_period,
    streak_details,
    streaks,
    subtract_calendar_months,
)
from .models import (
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
)
from .normalization import (
    _finite_number,
    _optional_finite_value,
    _optional_text,
    _parse_api_datetime,
    _parse_aware_api_datetime,
    _parse_date,
    _weather_from_record,
    _weather_measurement_from_record,
    normalize_runs,
    normalize_vo2_measurements,
)
from .rendering import (
    _format_vo2_value,
    _heart_rate,
    _percentile,
    _svg_pace_chart,
    _svg_vo2_chart,
    _svg_weekly_chart,
    _uses_open_meteo,
    _vo2_section,
    _vo2_value_with_unit,
    _weather_condition,
    _weather_detail,
    _weather_details,
    _weather_measurement,
    _weather_source_label,
    _weather_source_markup,
    _weather_timestamp,
    _weather_wind_direction,
    _weekly_mileage,
    build_report,
    compass_direction,
)

__all__ = [
    name
    for name in globals()
    if name != "annotations" and not (name.startswith("__") and name.endswith("__"))
]

"""Simple weather cards and an optional shared advanced view."""

from __future__ import annotations

import html
import math
import re
from datetime import datetime, timezone
from typing import Any

from .metrics import format_date
from .models import (
    WEATHER_DISPLAY_TIMEZONE,
    WMO_WEATHER_CODES,
    WeatherMeasurement,
    WorkoutWeather,
)
from .normalization import _optional_finite_value, _parse_aware_api_datetime

WEATHER_CSS = """
    .weather-content { min-width: 0; }
    .weather-advanced { display: none; }
    #advanced-weather-toggle:checked ~ .weather-advanced,
    #advanced-weather-toggle:checked ~ .table-wrap .weather-advanced { display: block; }
    .weather-view-toggle { margin: 0 8px 18px 30px; accent-color: var(--forest-soft); cursor: pointer; }
    .weather-view-label { color: var(--forest-soft); font-size: .8rem; font-weight: 700; cursor: pointer; }
    .weather-methodology { margin: 0 30px 18px; padding: 12px 16px; border: 1px solid var(--line); border-radius: 10px; background: #f8faf6; }
    .weather-advanced-run { margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--line); }
    .weather-advanced h3, .weather-advanced h4 { margin: 0 0 12px; color: var(--forest-soft); font-size: .78rem; }
    .weather-advanced h4 { margin-top: 20px; }
    .weather-primary { align-items: start; }
    .weather-note { margin: 9px 0; color: var(--muted); font-size: .68rem; font-weight: 500; }
    .weather-detail small { display: block; margin-top: 4px; color: #80552f; font-size: .65rem; }
    .weather-sources-scroll { overflow-x: auto; }
    .weather-sources-table { width: 100%; min-width: 600px; border-collapse: collapse; }
    .weather-sources-table th, .weather-sources-table td { padding: 8px !important; text-align: left; white-space: normal; font-size: .64rem; font-weight: 500; vertical-align: top; }
    .weather-sources-table th { font-weight: 750; }
    .weather-timeline { display: flex; gap: 8px; padding: 0; margin: 10px 0; list-style: none; flex-wrap: wrap; }
    .weather-timeline li { flex-basis: 110px; min-width: 0; padding: 9px; border: 1px solid var(--line); border-radius: 8px; }
    .weather-timeline li > span:first-child { display: block; color: var(--muted); font-size: .62rem; }
    .weather-timeline strong { display: block; margin: 5px 0; font-size: .74rem; }
    .weather-rain-track { display: block; height: 5px; background: #e4e9e1; border-radius: 3px; }
    .weather-rain-track > span { display: block; height: 100%; background: var(--forest-soft); border-radius: 3px; }
    .weather-rain-track.missing { background: repeating-linear-gradient(135deg, #ddd 0 3px, transparent 3px 6px); }
    @media (max-width: 600px) { .weather-primary { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
"""

WEATHER_VIEW_CONTROL = """
      <input type="checkbox" id="advanced-weather-toggle" class="weather-view-toggle"
             aria-controls="recent-runs-table" aria-describedby="weather-view-help">
      <label for="advanced-weather-toggle" class="weather-view-label">Advanced weather</label>
      <span id="weather-view-help" class="sr-only">Show workout estimates, sources and precipitation timelines for the runs below.</span>
      <div class="weather-advanced weather-methodology">
        <p class="weather-note">The standard cards show the selected temperature and humidity plus hourly weather.
        Weather Hour identifies the hourly sample; its precipitation covers the preceding hour.</p>
        <p class="weather-note">Workout estimates cover elapsed time, including pauses. Partial precipitation intervals
        assume a uniform rate; maximum intensity is an interval mean, not an instantaneous peak. The timeline clips
        those intervals to the workout; rain timing within an interval is unknown. Temperature and wind averages
        use linear interpolation between valid samples. Missing data is not zero.</p>
        <p class="weather-note">Coverage counts returned model intervals; 100% coverage does not mean 100% accuracy.
        Precipitation is water-equivalent accumulation. Feels-like temperature and conditions describe the hourly
        sample. Apple Health temperature and humidity retain their independent sources.</p>
      </div>
"""


def _weather_measurement(
    value: float | None,
    unit: str,
    *,
    decimal_places: int = 1,
    show_trace: bool = False,
    fixed_precision: bool = False,
) -> str:
    if value is None:
        return "&mdash;"

    value_text = f"{value:.{decimal_places}f}"
    if not fixed_precision:
        value_text = value_text.rstrip("0").rstrip(".")
    if show_trace and value > 0 and value_text == "0":
        value_text = f"&lt;{10**-decimal_places:.{decimal_places}f}"
    normalized_unit = re.sub(r"[\s_]", "", unit).casefold()
    unit_label = {
        "degf": "°F",
        "fahrenheit": "°F",
        "°f": "°F",
        "degc": "°C",
        "celsius": "°C",
        "°c": "°C",
        "percent": "%",
        "percentage": "%",
        "pct": "%",
        "degree": "°",
        "degrees": "°",
        "deg": "°",
        "kmh": "km/h",
        "kph": "km/h",
        "mp/h": "mph",
    }.get(normalized_unit, unit)
    unit_text = html.escape(unit_label)
    if not unit_text:
        return value_text
    separator = "" if unit_label.startswith(("%", "°")) else " "
    return f'{value_text}<span class="unit">{separator}{unit_text}</span>'


def _weather_source_label(source: str) -> str:
    normalized = source.strip().casefold()
    label = {
        "apple-health": "Apple Health",
        "open-meteo": "Open-Meteo",
    }.get(normalized, source)
    return html.escape(label)


def _weather_source_markup(source: str) -> str:
    return (
        f'<span class="weather-source">{_weather_source_label(source)}</span>'
        if source
        else ""
    )


def compass_direction(angle: float) -> str:
    """Convert degrees clockwise from north to an eight-point compass label."""
    directions = (
        "North",
        "Northeast",
        "East",
        "Southeast",
        "South",
        "Southwest",
        "West",
        "Northwest",
    )
    normalized_angle = angle % 360
    index = math.floor(normalized_angle / 45 + 0.5) % len(directions)
    return directions[index]


def _weather_wind_direction(measurement: WeatherMeasurement) -> str:
    if measurement.value is None:
        return "&mdash;"
    degrees = _weather_measurement(measurement.value, measurement.unit)
    return (
        f'<span class="compass-direction">{compass_direction(measurement.value)}</span>'
        f'<span class="direction-degrees">({degrees})</span>'
    )


def _weather_detail(label: str, value_html: str, source: str = "") -> str:
    return (
        '<div class="weather-detail">'
        f"<span>{label}</span><strong>{value_html}</strong>"
        f"{_weather_source_markup(source)}</div>"
    )


def _weather_condition(code: int | None) -> str:
    if code is None:
        return "&mdash;"
    description = WMO_WEATHER_CODES.get(code)
    return (
        description if description is not None else f"Unknown conditions (WMO {code})"
    )


def _weather_timestamp(value: str) -> str:
    parsed = _parse_aware_api_datetime(value)
    if parsed is None:
        return "&mdash;"
    local_weather_hour = parsed.astimezone(WEATHER_DISPLAY_TIMEZONE)
    timestamp = html.escape(local_weather_hour.isoformat(timespec="seconds"), quote=True)
    display = (
        f"{format_date(local_weather_hour.date())} · "
        f"{local_weather_hour.strftime('%I:%M %p %Z').lstrip('0')}"
    )
    return f'<time datetime="{timestamp}">{display}</time>'


def _legacy_weather_details(weather: WorkoutWeather) -> str:
    provider = (
        _weather_source_label(weather.provider) if weather.provider else "&mdash;"
    )
    details = [
        _weather_detail(
            "Temperature",
            _weather_measurement(
                weather.temperature.value,
                weather.temperature.unit,
            ),
            weather.temperature.source if weather.temperature.value is not None else "",
        ),
        _weather_detail(
            "Feels like",
            _weather_measurement(
                weather.apparent_temperature.value,
                weather.apparent_temperature.unit,
            ),
            weather.apparent_temperature.source
            if weather.apparent_temperature.value is not None
            else "",
        ),
        _weather_detail(
            "Humidity",
            _weather_measurement(weather.humidity.value, weather.humidity.unit),
            weather.humidity.source if weather.humidity.value is not None else "",
        ),
        _weather_detail(
            "Wind speed",
            _weather_measurement(
                weather.wind_speed.value,
                weather.wind_speed.unit,
            ),
            weather.wind_speed.source if weather.wind_speed.value is not None else "",
        ),
        _weather_detail(
            "Wind gusts",
            _weather_measurement(
                weather.wind_gusts.value,
                weather.wind_gusts.unit,
            ),
            weather.wind_gusts.source if weather.wind_gusts.value is not None else "",
        ),
        _weather_detail(
            "Wind direction",
            _weather_wind_direction(weather.wind_direction),
            weather.wind_direction.source
            if weather.wind_direction.value is not None
            else "",
        ),
        _weather_detail(
            "Precipitation",
            _weather_measurement(
                weather.precipitation.value,
                weather.precipitation.unit,
                decimal_places=2,
                show_trace=True,
            ),
            weather.precipitation.source
            if weather.precipitation.value is not None
            else "",
        ),
        _weather_detail(
            "Conditions", _weather_condition(weather.code), weather.code_source
        ),
        _weather_detail(
            "Weather Hour",
            _weather_timestamp(weather.timestamp),
        ),
        _weather_detail("Provider", provider),
    ]
    return '<div class="weather-grid">' + "".join(details) + "</div>"


def _coverage_text(value: Any) -> str:
    coverage = _optional_finite_value(value)
    if coverage is None or not 0 <= coverage <= 1:
        return "Not recorded"
    if coverage == 1:
        return "100%"
    if coverage == 0:
        return "0%"
    # Incomplete coverage must never round up to a claim of complete data.
    if coverage < 0.001:
        return "<0.1%"
    return f"{math.floor(coverage * 1000) / 10:g}%"


def _source_name(component: dict[str, Any]) -> str:
    model = component.get("model")
    if model == "best_match":
        return "Open-Meteo · provider-selected model (not reported)"
    name = {
        "ncep_hrrr_conus_15min": "HRRR native 15-minute (ncep_hrrr_conus_15min)",
        "gfs_hrrr": "HRRR alias (gfs_hrrr; native resolution not recorded)",
    }.get(str(model), str(model or "model not recorded"))
    return f"{component.get('provider') or 'Source not recorded'} · {name}"


def _weather_sources(weather: WorkoutWeather) -> str:
    rows = []
    for key, label in (
        ("precipitation", "Workout precipitation"),
        ("temperature", "Average temperature"),
        ("wind_speed", "Average wind speed"),
        ("start_hour", "Hourly sample: feels like, conditions, wind"),
        ("hrrr_precipitation", "Retained HRRR evidence"),
    ):
        component = weather.duration_summary.get(key)
        if not isinstance(component, dict):
            continue
        if key == "hrrr_precipitation" and component == weather.duration_summary.get(
            "precipitation"
        ):
            continue
        resolution = _optional_finite_value(component.get("resolution_seconds"))
        interval = (
            f"{resolution / 60:g} min"
            if resolution and resolution > 0
            else "Not recorded"
        )
        status = str(component.get("status") or "Not recorded").replace("_", " ")
        endpoint = str(component.get("source_endpoint") or "Not recorded").replace(
            "_", " "
        )
        retrieval = str(component.get("retrieved_at") or "")
        retrieved_html = _weather_timestamp(retrieval)
        cells = [
            html.escape(label),
            html.escape(_source_name(component)),
            html.escape(interval),
            html.escape(status + " · " + endpoint),
            html.escape(_coverage_text(component.get("coverage_fraction"))),
            f'<span title="{html.escape(retrieval, quote=True)}">{retrieved_html}</span>',
        ]
        rows.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
    if not isinstance(weather.duration_summary.get("start_hour"), dict):
        rows.append(
            "<tr><td>Hourly sample: feels like, conditions, wind</td>"
            '<td colspan="5">Open-Meteo · original retrieval/model provenance not recorded in this summary</td></tr>'
        )
    return (
        '<h4>Weather data sources</h4>'
        '<div class="weather-sources-scroll"><table class="weather-sources-table">'
        "<thead><tr><th>Metric</th><th>Source / requested model</th><th>Output interval</th>"
        "<th>Status / endpoint</th><th>Data coverage</th><th>Retrieved</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table></div>"
    )


def _interval_time(timestamp: float) -> str:
    try:
        local = datetime.fromtimestamp(timestamp, timezone.utc).astimezone(
            WEATHER_DISPLAY_TIMEZONE
        )
    except (OverflowError, OSError, ValueError):
        return "Unavailable"
    # Include seconds and zone to distinguish clipped segments and DST repeats.
    return local.strftime("%I:%M:%S %p %Z").lstrip("0")


def _precipitation_timeline(summary: dict[str, Any]) -> str:
    component = summary.get("precipitation")
    if not isinstance(component, dict) or not isinstance(
        component.get("intervals"), list
    ):
        return ""
    start = _optional_finite_value(summary.get("start_ts"))
    end = _optional_finite_value(summary.get("end_ts"))
    if start is None or end is None or end <= start:
        return ""
    segments = []
    source_unit = component.get("source_unit", component.get("unit"))
    if not isinstance(source_unit, str) or source_unit not in {"inch", "mm"}:
        return ""
    factor = 1 / 25.4 if source_unit == "mm" else 1
    for interval in component["intervals"]:
        if not isinstance(interval, dict):
            continue
        left = _optional_finite_value(interval.get("start_ts"))
        right = _optional_finite_value(interval.get("end_ts"))
        if left is None or right is None or right <= left:
            continue
        a, b = max(start, left), min(end, right)
        if b <= a:
            continue
        amount = _optional_finite_value(interval.get("amount"))
        rate = (
            amount * factor * 3600 / (right - left)
            if amount is not None and amount >= 0
            else None
        )
        segments.append((a, b, left, right, rate))
    if not segments:
        return ""
    highest = max((segment[4] or 0 for segment in segments), default=0)
    cells = []
    for a, b, left, right, rate in segments:
        value = _weather_measurement(
            rate, "inch/hour", decimal_places=3, show_trace=True
        )
        if rate is None:
            value = "Missing interval"
        width = 100 * rate / highest if rate is not None and highest > 0 else 0
        original = f"Source interval {_interval_time(left)}–{_interval_time(right)}; workout overlap {b - a:g} seconds"
        cells.append(
            f'<li style="flex-grow:{b - a:g}" title="{html.escape(original, quote=True)}">'
            f"<span>{html.escape(_interval_time(a))}–{html.escape(_interval_time(b))}</span>"
            f'<strong>{value}</strong><span class="weather-rain-track{" missing" if rate is None else ""}">'
            f'<span style="width:{width:.2f}%"></span></span></li>'
        )
    return (
        '<h4>Precipitation timeline</h4>'
        '<ol class="weather-timeline">' + "".join(cells) + "</ol>"
    )


def _weather_details(weather: WorkoutWeather) -> str:
    if not weather.duration_summary:
        return _legacy_weather_details(weather)
    cards = []
    for key, metric, label, digits in (
        ("precipitation", "estimated_total", "Estimated workout precipitation", 3),
        ("precipitation", "max_intensity", "Maximum interval precipitation rate", 3),
        ("temperature", "average", "Average workout temperature", 1),
        ("wind_speed", "average", "Average workout wind speed", 1),
    ):
        component = weather.duration_summary.get(key)
        if not isinstance(component, dict):
            component = {}
        value = _optional_finite_value(component.get(metric))
        coverage = _optional_finite_value(component.get("coverage_fraction"))
        incomplete = component.get("complete") is False or (
            coverage is not None and coverage < 1
        )
        if incomplete:
            value = None
        unit = str(
            component.get("intensity_unit" if metric == "max_intensity" else "unit")
            or ""
        )
        rendered = _weather_measurement(
            value,
            unit,
            decimal_places=digits,
            fixed_precision=key != "precipitation",
            show_trace=key == "precipitation",
        )
        card = _weather_detail(label, rendered)
        if incomplete:
            note = html.escape(_coverage_text(component.get("coverage_fraction")))
            card = card.replace(
                "</div>", f"<small>Incomplete data · {note} coverage</small></div>"
            )
        cards.append(card)
    sample = weather.duration_summary.get("start_hour")
    model_temperature = ""
    if isinstance(sample, dict) and weather.temperature.source != "open-meteo":
        model_temperature = _weather_detail(
            "Model temperature (sample)",
            _weather_measurement(
                _optional_finite_value(sample.get("temperature")),
                str(sample.get("temperature_unit") or ""),
                fixed_precision=True,
            ),
            str(sample.get("provider") or ""),
        )
    return (
        '<div class="weather-content">'
        + _legacy_weather_details(weather)
        + '<div class="weather-advanced weather-advanced-run">'
        '<h3>Workout weather estimates</h3><div class="weather-grid weather-primary">'
        + "".join(cards)
        + model_temperature
        + "</div>"
        + _weather_sources(weather)
        + _precipitation_timeline(weather.duration_summary)
        + "</div></div>"
    )


def _uses_open_meteo(weather: WorkoutWeather) -> bool:
    sources = (
        weather.temperature.source,
        weather.humidity.source,
        weather.apparent_temperature.source,
        weather.wind_speed.source,
        weather.wind_direction.source,
        weather.wind_gusts.source,
        weather.precipitation.source,
        weather.code_source,
        weather.provider,
    )
    return any(source.strip().casefold() == "open-meteo" for source in sources)

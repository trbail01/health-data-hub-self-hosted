"""Self-contained SVG and HTML report rendering."""

# ruff: noqa: PLC0414 -- same-name imports preserve existing weather exports.

from __future__ import annotations

import html
import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date, datetime, timedelta

from .metrics import (
    KILOMETERS_PER_MILE,
    aggregate_pace,
    average_available,
    fastest_distance_effort,
    qualifying_distance_efforts,
    format_date,
    format_duration,
    format_pace,
    format_start_time,
    format_total_time,
    streak_details,
    subtract_calendar_months,
)
from .models import (
    DEFAULT_VO2_LOOKBACK_MONTHS,
    ReportError,
    Run,
    RunningDynamics,
    VO2Measurement,
)
from .themes import THEME_ART, THEME_CONTROL, THEME_CSS, THEME_SCRIPT, season_for
from .weather import (
    WEATHER_CSS,
    WEATHER_VIEW_CONTROL,
)
from .weather import (
    _uses_open_meteo as _uses_open_meteo,
)
from .weather import (
    _weather_condition as _weather_condition,
)
from .weather import (
    _weather_detail as _weather_detail,
)
from .weather import (
    _weather_details as _weather_details,
)
from .weather import (
    _weather_measurement as _weather_measurement,
)
from .weather import (
    _weather_source_label as _weather_source_label,
)
from .weather import (
    _weather_source_markup as _weather_source_markup,
)
from .weather import (
    _weather_timestamp as _weather_timestamp,
)
from .weather import (
    _weather_wind_direction as _weather_wind_direction,
)
from .weather import (
    compass_direction as compass_direction,
)


def _percentile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower_index = math.floor(position)
    upper_index = math.ceil(position)
    if lower_index == upper_index:
        return ordered[lower_index]
    weight = position - lower_index
    return ordered[lower_index] * (1 - weight) + ordered[upper_index] * weight


def _svg_pace_chart(runs: Sequence[Run]) -> str:
    visible = list(runs[-30:])
    width, height = 900, 270
    left, right, top, bottom = 62, 24, 24, 46
    chart_width = width - left - right
    chart_height = height - top - bottom
    values = [run.pace_min_per_mile for run in visible]
    minimum, maximum = min(values), max(values)
    if len(values) >= 12:
        lower_core = _percentile(values, 0.10)
        upper_core = _percentile(values, 0.90)
        core_span = max(upper_core - lower_core, 0.5)
        low_anchor = lower_core if minimum < lower_core - core_span * 1.5 else minimum
        high_anchor = upper_core if maximum > upper_core + core_span * 1.5 else maximum
    else:
        low_anchor, high_anchor = minimum, maximum
    padding = max((high_anchor - low_anchor) * 0.12, 0.15)
    low, high = low_anchor - padding, high_anchor + padding

    def x_at(index: int) -> float:
        return left + (chart_width * index / max(1, len(visible) - 1))

    def y_at(value: float) -> float:
        clipped = min(max(value, low), high)
        return top + chart_height * (clipped - low) / max(0.01, high - low)

    run_points = " ".join(
        f"{x_at(index):.1f},{y_at(value):.1f}" for index, value in enumerate(values)
    )
    rolling: list[tuple[int, float]] = []
    for index in range(6, len(values)):
        rolling.append((index, sum(values[index - 6 : index + 1]) / 7))
    rolling_points = " ".join(
        f"{x_at(index):.1f},{y_at(value):.1f}" for index, value in rolling
    )

    grid = []
    for fraction in (0.0, 0.5, 1.0):
        value = low + (high - low) * fraction
        y = y_at(value)
        grid.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" '
            'class="chart-grid" />'
            f'<text x="{left-10}" y="{y+4:.1f}" text-anchor="end" class="axis-label">'
            f"{format_pace(value)}</text>"
        )

    label_indexes = sorted({0, len(visible) // 2, len(visible) - 1})
    x_labels = "".join(
        f'<text x="{x_at(index):.1f}" y="{height-14}" text-anchor="middle" '
        f'class="axis-label">{visible[index].local_date.strftime("%b %d")}</text>'
        for index in label_indexes
    )
    dots = "".join(
        f'<circle cx="{x_at(index):.1f}" cy="{y_at(value):.1f}" r="'
        f'{"5" if value < low or value > high else "3.5"}" class="pace-dot'
        f'{" pace-outlier" if value < low or value > high else ""}">'
        f"<title>{format_date(visible[index].local_date)} at "
        f"{format_start_time(visible[index].start_date)}: {format_pace(value)} per mile"
        f'{" (shown at chart edge)" if value < low or value > high else ""}</title>'
        "</circle>"
        for index, value in enumerate(values)
    )
    rolling_line = (
        f'<polyline points="{rolling_points}" class="trend-line" />' if rolling else ""
    )
    return (
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        'aria-labelledby="pace-chart-title pace-chart-desc">'
        '<title id="pace-chart-title">Pace trend</title>'
        '<desc id="pace-chart-desc">Minutes per mile for up to the latest 30 runs. '
        'Higher on the chart is faster. The bright line is the seven-run average. '
        'Extreme outliers are marked at the chart edge.</desc>'
        + "".join(grid)
        + f'<polyline points="{run_points}" class="pace-line" />'
        + rolling_line
        + dots
        + x_labels
        + "</svg>"
    )


def _weekly_mileage(runs: Sequence[Run], weeks: int = 10) -> list[tuple[date, float]]:
    totals: defaultdict[date, float] = defaultdict(float)
    for run in runs:
        week_start = run.local_date - timedelta(days=run.local_date.weekday())
        totals[week_start] += run.distance_mi
    last_week = runs[-1].local_date - timedelta(days=runs[-1].local_date.weekday())
    starts = [last_week - timedelta(weeks=offset) for offset in reversed(range(weeks))]
    return [(start, totals[start]) for start in starts]


def _svg_weekly_chart(runs: Sequence[Run]) -> str:
    weekly = _weekly_mileage(runs)
    width, height = 900, 270
    left, right, top, bottom = 52, 20, 24, 50
    chart_width = width - left - right
    chart_height = height - top - bottom
    maximum = max(miles for _, miles in weekly) or 1.0
    maximum *= 1.12
    slot = chart_width / len(weekly)
    bar_width = slot * 0.62

    grid = []
    for fraction in (0.0, 0.5, 1.0):
        value = maximum * fraction
        y = top + chart_height * (1 - fraction)
        grid.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" '
            'class="chart-grid" />'
            f'<text x="{left-9}" y="{y+4:.1f}" text-anchor="end" class="axis-label">'
            f"{value:.1f}</text>"
        )

    bars = []
    for index, (week_start, miles) in enumerate(weekly):
        bar_height = chart_height * miles / maximum
        x = left + index * slot + (slot - bar_width) / 2
        y = top + chart_height - bar_height
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_width:.1f}" '
            f'height="{bar_height:.1f}" rx="5" class="mileage-bar">'
            f"<title>Week of {format_date(week_start)}: {miles:.2f} miles</title></rect>"
        )
        if index % 2 == 0 or index == len(weekly) - 1:
            bars.append(
                f'<text x="{x + bar_width/2:.1f}" y="{height-15}" text-anchor="middle" '
                f'class="axis-label">{week_start.strftime("%b %d")}</text>'
            )

    return (
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        'aria-labelledby="weekly-chart-title weekly-chart-desc">'
        '<title id="weekly-chart-title">Weekly running mileage</title>'
        '<desc id="weekly-chart-desc">Total miles grouped by week for the latest ten weeks.</desc>'
        + "".join(grid)
        + "".join(bars)
        + "</svg>"
    )


def _format_vo2_value(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def _vo2_value_with_unit(value: float, unit: str) -> str:
    unit_text = html.escape(unit)
    unit_suffix = f'<span class="unit"> {unit_text}</span>' if unit_text else ""
    return f"{_format_vo2_value(value)}{unit_suffix}"


def _svg_vo2_chart(
    measurements: Sequence[VO2Measurement], period_start: date, period_end: date
) -> str:
    width, height = 1100, 310
    left, right, top, bottom = 74, 28, 30, 52
    chart_width = width - left - right
    chart_height = height - top - bottom
    values = [measurement.value for measurement in measurements]
    minimum, maximum = min(values), max(values)
    padding = max((maximum - minimum) * 0.14, abs(maximum) * 0.025, 0.5)
    low, high = minimum - padding, maximum + padding
    period_days = max(1, (period_end - period_start).days)

    def x_at(measurement: VO2Measurement) -> float:
        elapsed_days = (measurement.local_date - period_start).days
        position = min(max(elapsed_days / period_days, 0.0), 1.0)
        return left + chart_width * position

    def y_at(value: float) -> float:
        return top + chart_height * (high - value) / max(0.01, high - low)

    grid = []
    for fraction in (0.0, 0.5, 1.0):
        value = low + (high - low) * fraction
        y = y_at(value)
        grid.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" '
            'class="chart-grid" />'
            f'<text x="{left-10}" y="{y+4:.1f}" text-anchor="end" class="axis-label">'
            f"{_format_vo2_value(value)}</text>"
        )

    midpoint = period_start + timedelta(days=period_days // 2)
    label_dates = (period_start, midpoint, period_end)
    x_labels = "".join(
        f'<text x="{left + chart_width * index / 2:.1f}" y="{height-15}" '
        f'text-anchor="{"start" if index == 0 else "end" if index == 2 else "middle"}" '
        f'class="axis-label">{label_date.strftime("%b %d")}</text>'
        for index, label_date in enumerate(label_dates)
    )

    units = {measurement.unit for measurement in measurements}
    compatible_units = len(units) == 1
    unit = measurements[-1].unit if compatible_units else ""
    axis_unit = html.escape(unit) if unit else "mixed units" if not compatible_units else ""
    axis_label = f"VO₂ max ({axis_unit})" if axis_unit else "VO₂ max"
    points = " ".join(
        f"{x_at(measurement):.1f},{y_at(measurement.value):.1f}"
        for measurement in measurements
    )
    trend_line = (
        f'<polyline points="{points}" class="vo2-line" />'
        if compatible_units and len(measurements) > 1
        else ""
    )

    coordinates = [
        (round(x_at(measurement), 1), round(y_at(measurement.value), 1))
        for measurement in measurements
    ]
    coordinate_counts = Counter(coordinates)
    coordinate_seen: defaultdict[tuple[float, float], int] = defaultdict(int)
    dots = []
    for measurement, coordinate in zip(measurements, coordinates):
        occurrence = coordinate_seen[coordinate]
        coordinate_seen[coordinate] += 1
        radius = 4.5 + 1.8 * (coordinate_counts[coordinate] - occurrence - 1)
        unit_suffix = f" {html.escape(measurement.unit)}" if measurement.unit else ""
        dots.append(
            f'<circle cx="{coordinate[0]:.1f}" cy="{coordinate[1]:.1f}" '
            f'r="{radius:.1f}" class="vo2-dot">'
            f"<title>{format_date(measurement.local_date)}: "
            f"{_format_vo2_value(measurement.value)}{unit_suffix}</title></circle>"
        )

    latest = measurements[-1]
    latest_unit = f" {html.escape(latest.unit)}" if latest.unit else ""
    description = (
        f"{len(measurements)} VO2-max measurement"
        f"{'s' if len(measurements) != 1 else ''} from {format_date(period_start)} "
        f"through {format_date(period_end)}. Latest: {_format_vo2_value(latest.value)}"
        f"{latest_unit} on {format_date(latest.local_date)}."
    )
    return (
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        'aria-labelledby="vo2-chart-title vo2-chart-desc">'
        '<title id="vo2-chart-title">Six-month VO₂-max trend</title>'
        f'<desc id="vo2-chart-desc">{description}</desc>'
        + "".join(grid)
        + f'<text x="18" y="{top + chart_height / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 18 {top + chart_height / 2:.1f})" '
        f'class="axis-label">{axis_label}</text>'
        + trend_line
        + "".join(dots)
        + x_labels
        + "</svg>"
    )


def _vo2_section(
    measurements: Sequence[VO2Measurement], period_start: date, period_end: date
) -> str:
    heading = "VO₂ Max — Last 6 Months"
    date_range = f"{format_date(period_start)}–{format_date(period_end)}"
    if not measurements:
        return (
            '<section class="card chart-card vo2-card" aria-labelledby="vo2-section-title">'
            '<div class="chart-head"><div><p class="card-kicker">Cardiorespiratory trend</p>'
            f'<h2 id="vo2-section-title">{heading}</h2></div><p>{date_range}</p></div>'
            '<div class="empty-state" role="status">'
            '<strong>No VO₂-max measurements available in the last six months</strong>'
            '<span>The rest of the running report remains available.</span></div></section>'
        )

    earliest, latest = measurements[0], measurements[-1]
    units = {measurement.unit for measurement in measurements}
    compatible_units = len(units) == 1
    if len(measurements) < 2:
        change_value = "&mdash;"
        change_detail = "Requires at least two measurements"
    elif not compatible_units:
        change_value = "Not combined"
        change_detail = "Multiple units reported"
    else:
        change = latest.value - earliest.value
        sign = "+" if change > 0 else ""
        change_value = _vo2_value_with_unit(change, latest.unit)
        change_value = f"{sign}{change_value}"
        change_detail = "Earliest to latest"

    mixed_unit_note = (
        '<p class="vo2-note" role="note">Multiple units were returned. '
        "Points are shown, but no combined trend line or change is calculated.</p>"
        if not compatible_units
        else ""
    )
    measurement_label = "measurement" if len(measurements) == 1 else "measurements"
    return (
        '<section class="card chart-card vo2-card" aria-labelledby="vo2-section-title">'
        '<div class="chart-head"><div><p class="card-kicker">Cardiorespiratory trend</p>'
        f'<h2 id="vo2-section-title">{heading}</h2></div><p>{date_range}</p></div>'
        '<div class="vo2-summary" role="group" aria-label="VO₂-max summary">'
        f'<div><span>Latest value</span><strong>{_vo2_value_with_unit(latest.value, latest.unit)}</strong></div>'
        f'<div><span>Latest measurement</span><strong>{format_date(latest.local_date)}</strong></div>'
        f'<div><span>Period count</span><strong>{len(measurements)}</strong><small>{measurement_label}</small></div>'
        f'<div><span>Absolute change</span><strong>{change_value}</strong><small>{change_detail}</small></div>'
        "</div>"
        + mixed_unit_note
        + _svg_vo2_chart(measurements, period_start, period_end)
        + "</section>"
    )


def _heart_rate(value: float | None) -> str:
    return "&mdash;" if value is None else f"{value:.0f}"


def _running_unit_label(unit: str) -> str:
    normalized = re.sub(r"[\s_]", "", unit).casefold()
    return {
        "steps/min": "spm",
        "stepsperminute": "spm",
        "spm": "spm",
    }.get(normalized, unit)


def _running_metric(value: float | None, unit: str, digits: int) -> str:
    if value is None:
        return "&mdash;"
    value_text = f"{value:.{digits}f}"
    unit_text = html.escape(_running_unit_label(unit))
    return (
        value_text
        if not unit_text
        else f'{value_text}<span class="unit"> {unit_text}</span>'
    )


def _power_range(dynamics: RunningDynamics) -> str:
    minimum = dynamics.minimum_running_power
    maximum = dynamics.maximum_running_power
    if minimum is None and maximum is None:
        return ""

    unit = html.escape(_running_unit_label(dynamics.running_power_unit))
    suffix = f" {unit}" if unit else ""
    if minimum is not None and maximum is not None:
        label = f"{minimum:.0f}&ndash;{maximum:.0f}{suffix} range"
    elif minimum is not None:
        label = f"Minimum {minimum:.0f}{suffix}"
    else:
        assert maximum is not None
        label = f"Maximum {maximum:.0f}{suffix}"
    return f"<small>{label}</small>"


def _running_detail(label: str, value: str, note: str = "") -> str:
    return (
        '<div class="dynamics-detail">'
        f"<span>{label}</span><strong>{value}</strong>{note}</div>"
    )


def _running_dynamics_details(dynamics: RunningDynamics) -> str:
    values = (
        dynamics.average_running_speed,
        dynamics.average_running_power,
        dynamics.minimum_running_power,
        dynamics.maximum_running_power,
        dynamics.average_cadence,
        dynamics.average_stride_length,
        dynamics.average_ground_contact_time,
        dynamics.average_vertical_oscillation,
    )
    if not any(value is not None for value in values):
        return (
            '<p class="dynamics-empty">No advanced running metrics for this '
            "workout.</p>"
        )

    details = (
        _running_detail(
            "Average power",
            _running_metric(
                dynamics.average_running_power,
                dynamics.running_power_unit,
                0,
            ),
            _power_range(dynamics),
        ),
        _running_detail(
            "Derived cadence",
            _running_metric(dynamics.average_cadence, dynamics.cadence_unit, 0),
            (
                "<small>steps &divide; duration</small>"
                if dynamics.average_cadence is not None
                else ""
            ),
        ),
        _running_detail(
            "Average speed",
            _running_metric(
                dynamics.average_running_speed,
                dynamics.running_speed_unit,
                2,
            ),
        ),
        _running_detail(
            "Stride length",
            _running_metric(
                dynamics.average_stride_length,
                dynamics.stride_length_unit,
                2,
            ),
        ),
        _running_detail(
            "Ground contact",
            _running_metric(
                dynamics.average_ground_contact_time,
                dynamics.ground_contact_time_unit,
                0,
            ),
        ),
        _running_detail(
            "Vertical oscillation",
            _running_metric(
                dynamics.average_vertical_oscillation,
                dynamics.vertical_oscillation_unit,
                1,
            ),
        ),
    )
    return '<div class="dynamics-grid">' + "".join(details) + "</div>"


def _fastest_distance_card(runs: Sequence[Run], kilometers: int) -> str:
    run = fastest_distance_effort(runs, kilometers)
    if run is None:
        return ""
    count = len(qualifying_distance_efforts(runs, kilometers))
    run_label = "run" if count == 1 else "runs"
    seconds = getattr(run, f"first_{kilometers}k_elapsed_seconds")
    minutes = seconds / 60.0
    distance_mi = kilometers / KILOMETERS_PER_MILE
    name = "five" if kilometers == 5 else "ten"
    return (
        f'<article class="card fastest fastest-{name}-k" '
        f'aria-labelledby="fastest-{name}-k-title">'
        f'<p class="card-kicker" id="fastest-{name}-k-title">Fastest {kilometers}K</p>'
        f'<h2>{format_date(run.local_date)}</h2>'
        f'<p class="fastest-pace">{format_duration(minutes)} <span>elapsed</span></p>'
        f'<p class="feature-note">Best first-{kilometers}K time out of {count} qualifying {run_label} in this report period</p>'
        '<div class="feature-meta">'
        f'<span><strong>{format_start_time(run.start_date)}</strong> start time</span>'
        f'<span><strong>{format_pace(minutes / distance_mi)}</strong> / mile for {kilometers}K</span>'
        f'<span><strong>{run.distance_mi:.2f}</strong> mi full workout</span>'
        f'<span><strong>{_heart_rate(run.average_heart_rate)}</strong> workout avg bpm</span>'
        '</div>'
        f'<p class="feature-note">Workout start → {kilometers:.2f} km · Stops included<br>'
        'Estimated from distance samples · This report period</p></article>'
    )


def build_report(
    runs: Sequence[Run],
    *,
    title: str,
    recent_count: int,
    period_start: date | None = None,
    configured_limit: int | None = None,
    source_total: int | None = None,
    source_count: int | None = None,
    excluded_runs: int = 0,
    vo2_measurements: Sequence[VO2Measurement] = (),
    report_date: date | None = None,
) -> str:
    if not runs:
        raise ReportError("Cannot build a report without runs.")

    total_distance = sum(run.distance_mi for run in runs)
    total_duration = sum(run.duration_min for run in runs)
    total_calories = sum(run.active_energy or 0 for run in runs)
    run_days = len({run.local_date for run in runs})
    average_pace = aggregate_pace(runs)
    average_hr = average_available(run.average_heart_rate for run in runs)
    max_hr_values = [run.maximum_heart_rate for run in runs if run.maximum_heart_rate is not None]
    max_hr = max(max_hr_values) if max_hr_values else None
    fastest = min(runs, key=lambda run: run.pace_min_per_mile)
    # When distances tie, show the most recent session that reached that distance.
    longest_run = max(runs, key=lambda run: (run.distance_mi, run.sort_key))
    latest = runs[-1]
    report_start = period_start or runs[0].local_date
    if report_start > latest.local_date:
        raise ReportError("Report start cannot be after the latest run date.")
    calendar_days = (latest.local_date - report_start).days + 1
    non_running_days = max(0, calendar_days - run_days)
    consistency_percent = run_days / calendar_days * 100
    recent = list(runs[-recent_count:])
    previous = list(runs[-(recent_count * 2) : -recent_count])
    (
        latest_streak,
        longest_streak,
        longest_streak_start,
        longest_streak_end,
    ) = streak_details(runs)
    recent_pace = aggregate_pace(recent)
    recent_hr = average_available(run.average_heart_rate for run in recent)
    recent_distance = sum(run.distance_mi for run in recent)
    generated_at = datetime.now().astimezone()
    vo2_period_end = report_date or generated_at.date()
    vo2_period_start = subtract_calendar_months(
        vo2_period_end, DEFAULT_VO2_LOOKBACK_MONTHS
    )
    vo2_content = _vo2_section(
        vo2_measurements, vo2_period_start, vo2_period_end
    )

    if previous:
        seconds_change = round((aggregate_pace(previous) - recent_pace) * 60)
        if seconds_change > 1:
            comparison = f"{seconds_change}s faster than the previous {len(previous)}"
            comparison_class = "good"
        elif seconds_change < -1:
            comparison = f"{abs(seconds_change)}s slower than the previous {len(previous)}"
            comparison_class = "quiet"
        else:
            comparison = f"Even with the previous {len(previous)}"
            comparison_class = "quiet"
    else:
        comparison = "Building a comparison baseline"
        comparison_class = "quiet"

    rows = []
    for run in reversed(recent):
        highlight_class = " is-fastest" if run == fastest else ""
        fastest_badge = (
            '<span class="row-badge">Fastest</span>'
            if run == fastest
            else ""
        )
        rows.append(
            f'<tr class="run-summary-row{highlight_class}">'
            '<td class="date-cell">'
            f'<time datetime="{run.local_date.isoformat()}">{format_date(run.local_date)}</time>'
            f'<span>{run.local_date.strftime("%A")} · {format_start_time(run.start_date)}</span>'
            f"{fastest_badge}</td>"
            f'<td>{run.distance_mi:.2f}<span class="unit"> mi</span></td>'
            f'<td>{format_duration(run.duration_min)}</td>'
            f'<td class="pace-cell">{format_pace(run.pace_min_per_mile)}<span class="unit"> /mi</span></td>'
            f'<td>{_heart_rate(run.average_heart_rate)}<span class="unit"> bpm</span></td>'
            f'<td>{_heart_rate(run.maximum_heart_rate)}<span class="unit"> bpm</span></td>'
            f'<td>{"&mdash;" if run.active_energy is None else f"{run.active_energy:.0f}"}'
            '<span class="unit"> Cal</span></td>'
            "</tr>"
            f'<tr class="run-dynamics-row{highlight_class}">'
            '<td colspan="7"><div class="run-dynamics-band">'
            '<span class="dynamics-row-title">Running dynamics</span>'
            f"{_running_dynamics_details(run.dynamics)}</div></td></tr>"
            f'<tr class="run-weather-row{highlight_class}">'
            '<td colspan="7"><div class="run-weather-band">'
            '<span class="weather-row-title">Weather details</span>'
            f'{_weather_details(run.weather)}</div></td></tr>'
        )

    weather_attribution = (
        '<p class="weather-attribution">Weather data by '
        '<a href="https://open-meteo.com/" rel="noopener noreferrer">Open-Meteo</a>.</p>'
        if any(_uses_open_meteo(run.weather) for run in recent)
        else ""
    )

    loaded_count = source_count if source_count is not None else len(runs)
    cap_reached = configured_limit is not None and loaded_count >= configured_limit
    partial_total = source_total is not None and source_total > loaded_count
    coverage_notice = ""
    if cap_reached or partial_total:
        total_copy = f" of {source_total:,}" if partial_total else ""
        coverage_notice = (
            '<div class="notice" role="status"><strong>Report scope:</strong> '
            f"the API returned {loaded_count:,}{total_copy} runs. Totals may be partial; "
            "verify the API response and date-range coverage.</div>"
        )

    escaped_title = html.escape(title)
    average_hr_text = "No data" if average_hr is None else f"{average_hr:.0f} bpm"
    recent_hr_text = "No data" if recent_hr is None else f"{recent_hr:.0f} bpm"
    max_hr_text = "No data" if max_hr is None else f"{max_hr:.0f} bpm"
    hr_count = sum(run.average_heart_rate is not None for run in runs)
    day_label = "day" if latest_streak == 1 else "days"
    longest_day_label = "day" if longest_streak == 1 else "days"
    run_day_label = "running day" if run_days == 1 else "distinct running days"
    non_running_label = "non-running day" if non_running_days == 1 else "non-running days"
    run_scope = "current running block" if excluded_runs else "workouts loaded"
    excluded_note = (
        f" <span>{excluded_runs:,} earlier {'workout was' if excluded_runs == 1 else 'workouts were'} "
        "excluded from current-block statistics.</span>"
        if excluded_runs
        else ""
    )

    return f"""<!doctype html>
<html lang="en" data-season="{season_for(vo2_period_end)}" data-holiday="">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex,nofollow,noarchive">
  <meta name="color-scheme" content="light">
  <title>{escaped_title}</title>
  <style>
    * {{ box-sizing: border-box; }}
    html {{ background: var(--paper); }}
    body {{
      margin: 0;
      color: var(--ink);
      background:
        radial-gradient(circle at 12% 0%, rgba(216, 255, 114, .18), transparent 28rem),
        var(--paper);
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      line-height: 1.5;
    }}
    .shell {{ width: min(1180px, calc(100% - 32px)); margin: 0 auto; padding: 28px 0 52px; }}
    .hero {{
      position: relative;
      overflow: hidden;
      padding: clamp(28px, 5vw, 58px);
      color: white;
      border-radius: 28px;
      background: linear-gradient(135deg, #0b302d 0%, #174c46 72%, #215d54 100%);
      box-shadow: var(--shadow);
    }}
    .hero::after {{
      content: "";
      position: absolute;
      width: 320px;
      height: 320px;
      right: -100px;
      top: -145px;
      border: 54px solid rgba(216, 255, 114, .12);
      border-radius: 50%;
    }}
    .eyebrow {{
      margin: 0 0 12px;
      color: var(--lime);
      font-size: .76rem;
      font-weight: 800;
      letter-spacing: .17em;
      text-transform: uppercase;
    }}
    .hero-grid {{ position: relative; z-index: 1; display: grid; grid-template-columns: 1.5fr .8fr; gap: 36px; align-items: end; }}
    h1 {{ margin: 0; max-width: 750px; font-size: clamp(2.5rem, 7vw, 5.5rem); line-height: .96; letter-spacing: -.055em; }}
    .hero-copy {{ max-width: 650px; margin: 20px 0 0; color: #dce9e4; font-size: 1.05rem; }}
    .hero-latest {{ padding: 22px; border: 1px solid rgba(255,255,255,.18); border-radius: 20px; background: rgba(2, 27, 25, .25); backdrop-filter: blur(6px); }}
    .hero-latest span {{ display: block; color: #b8cac5; font-size: .75rem; font-weight: 750; letter-spacing: .12em; text-transform: uppercase; }}
    .hero-latest strong {{ display: block; margin-top: 7px; color: var(--lime); font-size: clamp(2.3rem, 5vw, 4rem); line-height: 1; }}
    .hero-latest p {{ margin: 9px 0 0; color: #e6efec; }}
    .stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 18px 0; }}
    .stat {{ min-width: 0; padding: 20px; border: 1px solid var(--line); border-radius: 18px; background: var(--card); box-shadow: 0 7px 25px rgba(25,53,50,.045); }}
    .stat span {{ display: block; color: var(--muted); font-size: .72rem; font-weight: 800; letter-spacing: .09em; text-transform: uppercase; }}
    .stat strong {{ display: block; margin-top: 7px; font-size: clamp(1.45rem, 2.5vw, 2.1rem); line-height: 1.05; letter-spacing: -.04em; }}
    .stat small {{ display: block; min-height: 1.3em; margin-top: 8px; color: var(--muted); font-size: .75rem; }}
    .stat-distance {{ border-color: #bdd37e; background: linear-gradient(145deg, #f7ffe3, #fffefa); }}
    .stat-distance span {{ color: #54751c; }}
    .stat-distance strong {{ color: var(--forest); }}
    .notice {{ margin: 18px 0; padding: 14px 18px; border: 1px solid #efd4a3; border-radius: 14px; background: #fff7e7; color: #634817; }}
    .features {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 270px), 1fr)); gap: 18px; align-items: stretch; margin: 18px 0; }}
    .card {{ padding: clamp(22px, 4vw, 34px); border: 1px solid var(--line); border-radius: 22px; background: var(--card); box-shadow: var(--shadow); }}
    .card-kicker {{ margin: 0; color: var(--lime-deep); font-size: .74rem; font-weight: 850; letter-spacing: .13em; text-transform: uppercase; }}
    h2 {{ margin: 6px 0 0; font-size: clamp(1.55rem, 3vw, 2.25rem); letter-spacing: -.035em; }}
    .fastest {{ padding: 24px; color: white; border: 0; background: var(--forest); }}
    .fastest-five-k, .fastest-ten-k {{ background: #235b50; }}
    .fastest .card-kicker {{ color: var(--lime); }}
    .fastest h2 {{ font-size: clamp(1.35rem, 2.2vw, 1.8rem); }}
    .fastest-pace {{ margin: 12px 0 3px; color: var(--lime); font-size: clamp(2.8rem, 5vw, 4.2rem); font-weight: 850; line-height: .9; letter-spacing: -.065em; }}
    .fastest-pace span {{ font-size: .85rem; font-weight: 750; letter-spacing: 0; }}
    .feature-meta {{ display: flex; flex-wrap: wrap; gap: 8px 18px; margin-top: 18px; color: #d7e5e1; font-size: .82rem; }}
    .feature-meta strong {{ color: white; }}
    .feature-note {{ margin: 18px 0 0; color: #d7e5e1; font-size: .75rem; line-height: 1.5; }}
    .form-number {{ margin: 20px 0 0; font-size: clamp(3.1rem, 7vw, 5rem); font-weight: 850; line-height: .9; letter-spacing: -.065em; }}
    .form-number span {{ font-size: .95rem; letter-spacing: 0; }}
    .comparison {{ display: inline-flex; margin: 16px 0 22px; padding: 6px 10px; border-radius: 999px; font-size: .8rem; font-weight: 750; }}
    .comparison.good {{ color: #244311; background: #e8fac1; }}
    .comparison.quiet {{ color: #4d5c5d; background: #edf0eb; }}
    .mini-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; padding-top: 18px; border-top: 1px solid var(--line); }}
    .mini-grid span {{ display: block; color: var(--muted); font-size: .72rem; }}
    .mini-grid strong {{ display: block; margin-top: 4px; font-size: 1.05rem; }}
    .charts {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin: 18px 0; }}
    .chart-card {{ padding: 24px 24px 14px; }}
    .chart-head {{ display: flex; justify-content: space-between; gap: 18px; align-items: baseline; margin-bottom: 8px; }}
    .chart-head p {{ margin: 0; color: var(--muted); font-size: .82rem; }}
    svg {{ display: block; width: 100%; height: auto; overflow: visible; }}
    .chart-grid {{ stroke: #dfe4de; stroke-width: 1; stroke-dasharray: 4 5; }}
    .axis-label {{ fill: #768183; font-size: 12px; font-family: inherit; }}
    .pace-line {{ fill: none; stroke: #9eb4ae; stroke-width: 2; }}
    .trend-line {{ fill: none; stroke: var(--coral); stroke-width: 5; stroke-linecap: round; stroke-linejoin: round; }}
    .pace-dot {{ fill: var(--forest); stroke: white; stroke-width: 2; }}
    .pace-outlier {{ fill: white; stroke: var(--coral); stroke-width: 4; }}
    .mileage-bar {{ fill: var(--forest-soft); }}
    .vo2-card {{ margin: 18px 0; }}
    .vo2-summary {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 22px 0 12px; }}
    .vo2-summary > div {{ min-width: 0; padding: 14px 16px; border: 1px solid var(--line); border-radius: 14px; background: #f8faf5; }}
    .vo2-summary span {{ display: block; color: var(--muted); font-size: .69rem; font-weight: 800; letter-spacing: .08em; text-transform: uppercase; }}
    .vo2-summary strong {{ display: block; margin-top: 5px; font-size: 1.12rem; }}
    .vo2-summary small {{ display: block; margin-top: 3px; color: var(--muted); font-size: .72rem; }}
    .vo2-line {{ fill: none; stroke: var(--coral); stroke-width: 4; stroke-linecap: round; stroke-linejoin: round; }}
    .vo2-dot {{ fill: var(--forest); stroke: white; stroke-width: 2.5; }}
    .vo2-note {{ margin: 12px 0; padding: 10px 12px; color: #634817; border-radius: 10px; background: #fff7e7; font-size: .82rem; }}
    .empty-state {{ display: grid; gap: 5px; margin-top: 22px; padding: 34px; color: var(--muted); border: 1px dashed #cdd5cb; border-radius: 16px; text-align: center; }}
    .empty-state strong {{ color: var(--ink); }}
    .table-card {{ padding: 0; overflow: hidden; }}
    .table-head {{ display: flex; justify-content: space-between; gap: 20px; align-items: end; padding: 28px 30px 20px; }}
    .table-head p {{ margin: 0; color: var(--muted); font-size: .85rem; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; min-width: 760px; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
    th {{ padding: 12px 18px; color: var(--muted); background: #f5f6f1; font-size: .69rem; letter-spacing: .08em; text-align: right; text-transform: uppercase; white-space: nowrap; }}
    th:first-child, td:first-child {{ padding-left: 30px; text-align: left; }}
    th:last-child, td:last-child {{ padding-right: 30px; }}
    td {{ padding: 15px 18px; border-top: 1px solid #e8ebe6; font-size: .92rem; font-weight: 650; text-align: right; white-space: nowrap; }}
    tbody tr:hover {{ background: #f8faf4; }}
    tbody tr.is-fastest {{ background: #f1f9dc; }}
    .date-cell time, .date-cell > span {{ display: block; }}
    .date-cell > span:not(.row-badge) {{ color: var(--muted); font-size: .73rem; font-weight: 500; }}
    .pace-cell {{ color: var(--forest-soft); font-size: 1.02rem; }}
    .unit {{ color: var(--muted); font-size: .72rem; font-weight: 500; }}
    .row-badge {{ display: inline-block !important; margin-top: 5px; padding: 2px 7px; color: #294218; border-radius: 999px; background: var(--lime); font-size: .62rem; font-weight: 800; letter-spacing: .05em; text-transform: uppercase; }}
    .run-dynamics-row td {{ padding: 0 30px 10px; border-top: 0; text-align: left; white-space: normal; }}
    .run-dynamics-band {{ display: grid; grid-template-columns: 112px minmax(0, 1fr); gap: 16px; align-items: start; padding: 14px 16px; border: 1px solid #dde7d5; border-radius: 14px; background: #f5f9f1; }}
    .is-fastest .run-dynamics-band {{ border-color: #c8dc96; background: #f3fae2; }}
    .dynamics-row-title {{ padding-top: 2px; color: var(--forest-soft); font-size: .68rem; font-weight: 850; letter-spacing: .08em; text-transform: uppercase; }}
    .dynamics-grid {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 14px 18px; }}
    .dynamics-detail > span {{ display: block; color: var(--muted); font-size: .62rem; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; }}
    .dynamics-detail strong {{ display: block; margin-top: 2px; font-size: .86rem; overflow-wrap: anywhere; }}
    .dynamics-detail small {{ display: block; margin-top: 2px; color: var(--muted); font-size: .64rem; font-weight: 500; }}
    .dynamics-empty {{ margin: 0; color: var(--muted); font-size: .78rem; }}
    .run-weather-row td {{ padding: 0 30px 18px; border-top: 0; text-align: left; white-space: normal; }}
    .run-weather-band {{ display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 16px; align-items: start; padding: 14px 16px; border: 1px solid #e3e8e0; border-radius: 14px; background: #f8faf6; }}
    .is-fastest .run-weather-band {{ border-color: #cfdfa4; background: #f7fce9; }}
    .weather-row-title {{ padding-top: 2px; color: var(--forest-soft); font-size: .68rem; font-weight: 850; letter-spacing: .08em; text-transform: uppercase; }}
    .weather-source {{ display: block; margin-top: 3px; color: var(--muted); font-size: .64rem; font-weight: 500; overflow-wrap: anywhere; }}
    .weather-grid {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 14px 18px; }}
    .weather-detail > span:first-child {{ display: block; color: var(--muted); font-size: .62rem; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; }}
    .weather-detail strong {{ display: block; margin-top: 2px; font-size: .82rem; overflow-wrap: anywhere; }}
    .compass-direction {{ white-space: nowrap; }}
    .direction-degrees {{ display: block; color: var(--muted); font-size: .68rem; font-weight: 500; white-space: nowrap; }}
    .weather-attribution {{ margin: 0; padding: 12px 30px 16px; color: var(--muted); border-top: 1px solid #e8ebe6; font-size: .72rem; text-align: right; }}
    .weather-attribution a {{ color: var(--forest-soft); font-weight: 700; }}
    {WEATHER_CSS}
    footer {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 22px; padding: 22px 4px 0; color: var(--muted); font-size: .76rem; }}
    .sr-only {{ position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }}
    @media (max-width: 980px) {{
      .charts {{ grid-template-columns: 1fr; }}
      .dynamics-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
      .weather-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    }}
    @media (min-width: 721px) and (max-width: 1000px) {{
      .features {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .features > :last-child:nth-child(odd) {{ grid-column: 1 / -1; }}
    }}
    @media (max-width: 720px) {{
      .shell {{ width: min(100% - 20px, 1180px); padding-top: 10px; }}
      .hero {{ border-radius: 21px; }}
      .hero-grid, .features {{ grid-template-columns: 1fr; }}
      .stats {{ grid-template-columns: repeat(2, 1fr); }}
      .vo2-summary {{ grid-template-columns: repeat(2, 1fr); }}
      .mini-grid {{ grid-template-columns: 1fr; }}
      .run-dynamics-band {{ grid-template-columns: 1fr; gap: 10px; }}
      .dynamics-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .run-weather-band {{ grid-template-columns: 1fr; gap: 10px; }}
      .weather-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .chart-head, .table-head, footer {{ align-items: flex-start; flex-direction: column; }}
      .card {{ border-radius: 18px; }}
    }}
    @media print {{
      body {{ background: white; }}
      .shell {{ width: 100%; padding: 0; }}
      .hero, .card, .stat {{ box-shadow: none; break-inside: avoid; }}
      .charts {{ grid-template-columns: 1fr 1fr; }}
    }}
    {THEME_CSS}
  </style>
  {THEME_SCRIPT}
</head>
<body>
  <main class="shell">
    {THEME_CONTROL}
    <section class="hero" aria-labelledby="report-title">
      <div class="hero-grid">
        <div>
          <p class="eyebrow">Health Hub / Run Log</p>
          <h1 id="report-title">{escaped_title}</h1>
          <p class="hero-copy">A private, at-a-glance record of consistency, pace, and training volume from {format_date(report_start)} through {format_date(latest.local_date)}.</p>
        </div>
        <div class="hero-latest">
          <span>Latest streak</span>
          <strong>{latest_streak} {day_label}</strong>
          <p>Through {format_date(latest.local_date)}</p>
        </div>
      </div>
      {THEME_ART}
    </section>

    {coverage_notice}

    <section class="stats" aria-label="Overall running statistics">
      <div class="stat" data-metric="run-sessions"><span>Run sessions</span><strong>{len(runs):,}</strong><small>{run_days:,} {run_day_label} · {run_scope}</small></div>
      <div class="stat" data-metric="project-consistency"><span>Project consistency</span><strong>{consistency_percent:.0f}%</strong><small>{run_days:,} of {calendar_days:,} days · {non_running_days:,} {non_running_label}</small></div>
      <div class="stat"><span>Total distance</span><strong>{total_distance:,.2f}</strong><small>miles</small></div>
      <div class="stat"><span>Average pace</span><strong>{format_pace(average_pace)}</strong><small>per mile, distance-weighted</small></div>
      <div class="stat stat-distance" data-metric="longest-run"><span>Longest single run</span><strong>{longest_run.distance_mi:.2f} mi</strong><small>{format_date(longest_run.local_date)} · {format_start_time(longest_run.start_date)} · {format_duration(longest_run.duration_min)} elapsed</small></div>
      <div class="stat"><span>Time running</span><strong>{format_total_time(total_duration)}</strong><small>total duration</small></div>
      <div class="stat"><span>Longest streak</span><strong>{longest_streak} {longest_day_label}</strong><small>Started {format_date(longest_streak_start)} · through {format_date(longest_streak_end)}</small></div>
      <div class="stat"><span>Active energy</span><strong>{total_calories:,.0f}</strong><small>Calories recorded</small></div>
    </section>

    <section class="features" aria-label="Performance highlights">
      <article class="card fastest">
        <p class="card-kicker">Fastest run</p>
        <p class="feature-note">Fastest pace out of {len(runs)} {"run" if len(runs) == 1 else "runs"} in this report period</p>
        <h2>{format_date(fastest.local_date)}</h2>
        <p class="fastest-pace">{format_pace(fastest.pace_min_per_mile)} <span>/ mile</span></p>
        <div class="feature-meta">
          <span><strong>{format_start_time(fastest.start_date)}</strong> start time</span>
          <span><strong>{fastest.distance_mi:.2f}</strong> miles</span>
          <span><strong>{format_duration(fastest.duration_min)}</strong> elapsed</span>
          <span><strong>{_heart_rate(fastest.average_heart_rate)}</strong> avg bpm</span>
        </div>
      </article>

      {_fastest_distance_card(runs, 5)}
      {_fastest_distance_card(runs, 10)}

      <article class="card recent-form">
        <p class="card-kicker">Recent form</p>
        <h2>Latest {len(recent)} runs</h2>
        <p class="form-number">{format_pace(recent_pace)} <span>/ mile</span></p>
        <p class="comparison {comparison_class}">{comparison}</p>
        <div class="mini-grid">
          <div><span>Distance</span><strong>{recent_distance:.2f} mi</strong></div>
          <div><span>Avg heart rate</span><strong>{recent_hr_text}</strong></div>
          <div><span>Overall avg HR</span><strong>{average_hr_text}</strong></div>
        </div>
      </article>
    </section>

    <section class="charts" aria-label="Running trends">
      <article class="card chart-card">
        <div class="chart-head"><div><p class="card-kicker">Performance</p><h2>Pace trend</h2></div><p>Higher is faster · coral is 7-run avg</p></div>
        {_svg_pace_chart(runs)}
      </article>
      <article class="card chart-card">
        <div class="chart-head"><div><p class="card-kicker">Volume</p><h2>Weekly miles</h2></div><p>Latest 10 calendar weeks</p></div>
        {_svg_weekly_chart(runs)}
      </article>
    </section>

    <section class="card table-card" aria-labelledby="recent-runs-title">
      <div class="table-head">
        <div><p class="card-kicker">Run log</p><h2 id="recent-runs-title">Latest {len(recent)} runs</h2></div>
        <p>{hr_count} of {len(runs)} runs include heart-rate data · max recorded {max_hr_text}</p>
      </div>
      {WEATHER_VIEW_CONTROL}
      <div class="table-wrap" id="recent-runs-table">
        <table>
          <caption class="sr-only">The latest {len(recent)} running workouts</caption>
          <thead><tr><th scope="col">Date / time</th><th scope="col">Distance</th><th scope="col">Duration</th><th scope="col">Pace</th><th scope="col">Avg HR</th><th scope="col">Max HR</th><th scope="col">Energy</th></tr></thead>
          <tbody>{''.join(rows)}</tbody>
        </table>
      </div>
      {weather_attribution}
    </section>

    {vo2_content}

    <footer>
      <span>Generated locally from Health Data Hub. This page makes no external requests.{excluded_note}</span>
      <time datetime="{generated_at.isoformat(timespec='seconds')}">Built {generated_at.strftime('%Y-%m-%d %H:%M %Z')}</time>
      <a class="project-link" href="https://github.com/trbail01/health-data-hub-self-hosted" rel="noopener noreferrer">Get Health Data Hub on GitHub</a>
    </footer>
  </main>
</body>
</html>
"""

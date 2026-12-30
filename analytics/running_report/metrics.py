"""Running-report date, duration, pace, and streak calculations."""

from __future__ import annotations

import calendar
import math
from datetime import date, timedelta
from typing import Iterable, Sequence

from .models import ReportError, Run
from .normalization import _parse_api_datetime

KILOMETERS_PER_MILE = 1.609344
FIVE_K_DISTANCE_MI = 5.0 / KILOMETERS_PER_MILE
TEN_K_DISTANCE_MI = 10.0 / KILOMETERS_PER_MILE


def qualifying_distance_efforts(runs: Sequence[Run], kilometers: int) -> list[Run]:
    """Use identical eligibility for record selection and comparison counts."""
    if kilometers not in (5, 10):
        raise ValueError("Supported distances are 5K and 10K")
    field = f"first_{kilometers}k_elapsed_seconds"
    return [run for run in runs if getattr(run, field) is not None
                and math.isfinite(getattr(run, field)) and getattr(run, field) > 0]


def fastest_distance_effort(runs: Sequence[Run], kilometers: int) -> Run | None:
    """Rank backend opening-distance times; most recent session breaks ties."""
    eligible = qualifying_distance_efforts(runs, kilometers)
    field = f"first_{kilometers}k_elapsed_seconds"
    return max(eligible, key=lambda run: (-getattr(run, field), run.sort_key), default=None)


def fastest_five_k(runs: Sequence[Run]) -> Run | None:
    return fastest_distance_effort(runs, 5)


def fastest_ten_k(runs: Sequence[Run]) -> Run | None:
    return fastest_distance_effort(runs, 10)


def format_pace(minutes: float) -> str:
    total_seconds = max(0, round(minutes * 60))
    pace_minutes, seconds = divmod(total_seconds, 60)
    return f"{pace_minutes}:{seconds:02d}"


def format_duration(minutes: float) -> str:
    total_seconds = max(0, round(minutes * 60))
    hours, remainder = divmod(total_seconds, 3600)
    mins, seconds = divmod(remainder, 60)
    return f"{hours}:{mins:02d}:{seconds:02d}" if hours else f"{mins}:{seconds:02d}"


def format_total_time(minutes: float) -> str:
    total_minutes = round(minutes)
    hours, mins = divmod(total_minutes, 60)
    return f"{hours}h {mins:02d}m" if hours else f"{mins} min"


def format_date(value: date) -> str:
    return f"{value.strftime('%b')} {value.day}, {value.year}"


def format_start_time(value: str) -> str:
    """Format an API start timestamp without changing its encoded local offset."""
    parsed = _parse_api_datetime(value)
    if parsed is None:
        return "Time unavailable"
    return parsed.strftime("%I:%M %p").lstrip("0")


def subtract_calendar_months(value: date, months: int) -> date:
    if months < 0:
        raise ValueError("months must not be negative")
    month_index = value.year * 12 + value.month - 1 - months
    target_year, zero_based_month = divmod(month_index, 12)
    target_month = zero_based_month + 1
    target_day = min(value.day, calendar.monthrange(target_year, target_month)[1])
    return date(target_year, target_month, target_day)


def aggregate_pace(runs: Sequence[Run]) -> float:
    return sum(run.duration_min for run in runs) / sum(run.distance_mi for run in runs)


def average_available(values: Iterable[float | None]) -> float | None:
    available = [value for value in values if value is not None]
    return sum(available) / len(available) if available else None


def streak_details(runs: Sequence[Run]) -> tuple[int, int, date, date]:
    """Return latest and longest streak lengths plus the longest date span."""
    unique_dates = sorted({run.local_date for run in runs})
    if not unique_dates:
        raise ReportError("Cannot calculate streaks without runs.")

    running = longest = 1
    running_start = longest_start = longest_end = unique_dates[0]
    for previous, current in zip(unique_dates, unique_dates[1:]):
        if current - previous == timedelta(days=1):
            running += 1
        else:
            running = 1
            running_start = current
        # For equal-length streaks, report the most recent one.
        if running >= longest:
            longest = running
            longest_start = running_start
            longest_end = current
    return running, longest, longest_start, longest_end


def streaks(runs: Sequence[Run]) -> tuple[int, int]:
    latest, longest, _, _ = streak_details(runs)
    return latest, longest


def select_report_period(
    runs: Sequence[Run], *, since: date | None, gap_days: int | None
) -> list[Run]:
    """Select an explicit date range or the latest block after a long gap."""
    if since is not None:
        selected = [run for run in runs if run.local_date >= since]
        if not selected:
            raise ReportError(f"No running workouts were found on or after {since}.")
        return selected
    if gap_days is None:
        return list(runs)

    block_start = 0
    for index in range(1, len(runs)):
        gap = (runs[index].local_date - runs[index - 1].local_date).days
        if gap > gap_days:
            block_start = index
    return list(runs[block_start:])

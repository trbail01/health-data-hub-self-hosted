"""Elapsed time from workout start to the first 5,000 or 10,000 recorded meters."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

FIVE_K_METERS = 5_000.0
TEN_K_METERS = 10_000.0
DISTANCE_EPSILON_METERS = 1e-6
MAX_SAMPLE_SECONDS = 120
MAX_START_GAP_SECONDS = 5
MAX_SAMPLES = 10_000

_METERS_PER_UNIT = {
    "m": 1.0,
    "meter": 1.0,
    "meters": 1.0,
    "km": 1_000.0,
    "kilometer": 1_000.0,
    "kilometers": 1_000.0,
    "mi": 1_609.344,
    "mile": 1_609.344,
    "miles": 1_609.344,
}


@dataclass(frozen=True)
class DistanceSample:
    start_ts: int | None
    end_ts: int | None
    distance: float | None
    unit: str | None


def distance_in_meters(value: object, unit: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    factor = _METERS_PER_UNIT.get(unit.strip().lower()) if isinstance(unit, str) else None
    if factor is None or not math.isfinite(value) or value < 0:
        return None
    result = float(value) * factor
    return result if math.isfinite(result) else None


def first_distance_elapsed_seconds(
    start_ts: int | None,
    end_ts: int | None,
    workout_distance_m: float,
    samples: Sequence[DistanceSample],
    *,
    target_m: float = FIVE_K_METERS,
) -> float | None:
    """Estimate the crossing within a short distance interval, never from total pace.

    The caller must supply one source/device stream belonging to the workout.
    Validate the complete stream before returning a result: overlapping samples,
    coarse aggregates, and totals inconsistent with the workout are unavailable.
    Gaps between samples count as elapsed time, including pauses/stationary time.
    """
    if (
        target_m not in (FIVE_K_METERS, TEN_K_METERS)
        or start_ts is None
        or end_ts is None
        or end_ts <= start_ts
        or not math.isfinite(workout_distance_m)
        or workout_distance_m < target_m - DISTANCE_EPSILON_METERS
        or not samples
        or len(samples) > MAX_SAMPLES
    ):
        return None

    intervals: list[tuple[int, int, float]] = []
    for sample in samples:
        distance = distance_in_meters(sample.distance, sample.unit)
        if sample.start_ts is None or sample.end_ts is None or distance is None:
            return None
        seconds = sample.end_ts - sample.start_ts
        if seconds <= 0 or seconds > MAX_SAMPLE_SECONDS:
            return None
        left, right = max(start_ts, sample.start_ts), min(end_ts, sample.end_ts)
        if right <= left:
            continue
        # Samples that straddle a workout boundary contribute only their overlap.
        intervals.append((left, right, distance * (right - left) / seconds))

    intervals.sort()
    if not intervals or intervals[0][0] - start_ts > MAX_START_GAP_SECONDS:
        return None
    for previous, current in pairwise(intervals):
        if current[0] < previous[1]:
            return None

    total = math.fsum(distance for _, _, distance in intervals)
    # Do not scale the samples to force a result. This also rejects missing data
    # and accidentally combined sources even when an early crossing is possible.
    if total < target_m - DISTANCE_EPSILON_METERS or abs(total - workout_distance_m) > max(
        5, workout_distance_m * 0.01
    ):
        return None

    cumulative = 0.0
    for left, right, distance in intervals:
        following = cumulative + distance
        if distance > 0 and following >= target_m - DISTANCE_EPSILON_METERS:
            fraction = min(1.0, (target_m - cumulative) / distance)
            return (left - start_ts) + fraction * (right - left)
        cumulative = following
    return None


def first_five_k_elapsed_seconds(
    start_ts: int | None,
    end_ts: int | None,
    workout_distance_m: float,
    samples: Sequence[DistanceSample],
) -> float | None:
    """Compatibility entry point for the first 5 km."""
    return first_distance_elapsed_seconds(start_ts, end_ts, workout_distance_m, samples)

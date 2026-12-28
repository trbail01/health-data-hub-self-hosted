"""Load distance intervals for the bounded running-workout response."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from psycopg import Connection

from health_data_hub.api.database import DatabaseRow, fetch_all
from health_data_hub.api.models import FirstFiveK, FirstTenK
from health_data_hub.services.first_five_k import (
    DISTANCE_EPSILON_METERS,
    FIVE_K_METERS,
    MAX_SAMPLE_SECONDS,
    MAX_SAMPLES,
    TEN_K_METERS,
    DistanceSample,
    distance_in_meters,
    first_distance_elapsed_seconds,
)


def load_first_distance_efforts(
    connection: Connection[DatabaseRow], workouts: Sequence[DatabaseRow]
) -> dict[int, dict[str, FirstFiveK | FirstTenK]]:
    distances: dict[int, float] = {}
    for workout in workouts:
        distance = distance_in_meters(workout.get("distance"), workout.get("distance_unit"))
        if distance is not None and distance >= FIVE_K_METERS - DISTANCE_EPSILON_METERS:
            distances[workout["workout_id"]] = distance
    if not distances:
        return {}

    types = fetch_all(
        connection,
        "SELECT id FROM public.record_types WHERE identifier = %s ORDER BY id",
        ("HKQuantityTypeIdentifierDistanceWalkingRunning",),
    )
    if not types:
        return {}

    rows = fetch_all(
        connection,
        """
        SELECT w.id AS workout_id, w.start_ts AS workout_start_ts,
               w.end_ts AS workout_end_ts,
               sample.start_ts, sample.end_ts, sample.value_numeric, sample.unit
        FROM public.workouts AS w
        JOIN public.sources AS source
          ON source.name = w.source_name
         AND source.version = COALESCE(w.source_version, '')
        JOIN public.devices AS device ON device.raw_device = w.device
        JOIN LATERAL (
            SELECT r.start_ts, r.end_ts, r.value_numeric, r.unit
            FROM public.records AS r
            WHERE r.type_id = ANY(%s::bigint[])
              AND r.source_id = source.id AND r.device_id = device.id
              AND r.start_ts >= w.start_ts - %s
              AND r.start_ts < w.end_ts
              AND (r.end_ts IS NULL OR r.end_ts > w.start_ts)
            ORDER BY r.start_ts, r.end_ts, r.id
            LIMIT %s
        ) AS sample ON TRUE
        WHERE w.id = ANY(%s::bigint[])
          AND w.activity_type_short = 'running' AND w.deleted_at IS NULL
          AND w.start_ts IS NOT NULL AND w.end_ts > w.start_ts
        ORDER BY w.id, sample.start_ts, sample.end_ts
        """,
        ([row["id"] for row in types], MAX_SAMPLE_SECONDS, MAX_SAMPLES + 1, list(distances)),
        prepare=False,
    )
    grouped: dict[int, list[DatabaseRow]] = defaultdict(list)
    for row in rows:
        grouped[row["workout_id"]].append(row)

    results: dict[int, dict[str, FirstFiveK | FirstTenK]] = {}
    for workout_id, records in grouped.items():
        samples = [
            DistanceSample(row["start_ts"], row["end_ts"], row["value_numeric"], row["unit"])
            for row in records
        ]
        efforts: dict[str, FirstFiveK | FirstTenK] = {}
        for key, target, model in (
            ("first_5k", FIVE_K_METERS, FirstFiveK),
            ("first_10k", TEN_K_METERS, FirstTenK),
        ):
            elapsed = first_distance_elapsed_seconds(
                records[0]["workout_start_ts"],
                records[0]["workout_end_ts"],
                distances[workout_id],
                samples,
                target_m=target,
            )
            if elapsed is not None:
                efforts[key] = model(elapsed_seconds=elapsed)
        if efforts:
            results[workout_id] = efforts
    return results


def load_first_five_k(
    connection: Connection[DatabaseRow], workouts: Sequence[DatabaseRow]
) -> dict[int, FirstFiveK]:
    """Compatibility helper; the API loads both distances in one query."""
    return {
        key: effort
        for key, values in load_first_distance_efforts(connection, workouts).items()
        if isinstance(effort := values.get("first_5k"), FirstFiveK)
    }

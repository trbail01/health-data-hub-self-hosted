"""General workout discovery and details, independent of running analytics."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from psycopg import Connection

from health_data_hub.api.database import DatabaseRow, fetch_all, get_connection
from health_data_hub.api.models import (
    WorkoutDetail,
    WorkoutPage,
    WorkoutStatistic,
    WorkoutSummary,
    WorkoutTypeSummary,
)
from health_data_hub.api.pagination import decode_workout_cursor, encode_workout_cursor

router = APIRouter(tags=["workouts"])

# Page selection precedes statistics lookup. Only safe measurement fields are
# exposed; raw metadata, routes, device identifiers, and import paths stay private.
_WORKOUT_QUERY = """
WITH selected_workouts AS (
    SELECT w.* FROM public.workouts AS w
    WHERE {conditions}
    ORDER BY w.start_ts DESC NULLS LAST, w.id DESC
    LIMIT %s
)
SELECT w.id AS workout_id, w.activity_type AS activity_identifier,
       w.activity_type_short AS activity_type,
       w.start_date, w.end_date, w.start_ts, w.end_ts, w.local_date,
       w.timezone_offset_minutes, w.source_name, w.source_version,
       w.duration, w.duration_unit,
       w.total_distance AS distance, w.total_distance_unit AS distance_unit,
       w.total_energy_burned AS active_energy,
       w.total_energy_burned_unit AS active_energy_unit,
       COALESCE(stats.items, '[]'::jsonb) AS statistics
FROM selected_workouts AS w
LEFT JOIN LATERAL (
    SELECT jsonb_agg(jsonb_build_object(
        'type', s.type, 'type_short', s.type_short,
        'start_date', s.start_date, 'end_date', s.end_date,
        'start_ts', s.start_ts, 'end_ts', s.end_ts,
        'average', s.average, 'minimum', s.minimum, 'maximum', s.maximum,
        'sum', s.sum, 'most_recent', s.most_recent, 'unit', s.unit
    ) ORDER BY s.id) AS items
    FROM public.workout_statistics AS s WHERE s.workout_id = w.id
) AS stats ON true
ORDER BY w.start_ts DESC NULLS LAST, w.id DESC
"""


def _activity_label(activity_type: str | None) -> str:
    return activity_type.replace("_", " ").title() if activity_type else "Unknown"


def _workout_summary(row: DatabaseRow) -> dict[str, Any]:
    result = dict(row)
    result["activity_label"] = _activity_label(row["activity_type"])
    # Prefer a statistic spanning the full workout, then one with no stated
    # interval. Do not average segments, sum overlapping totals, or mix units.
    representatives: dict[str, dict[str, Any]] = {}
    ranks: dict[str, int] = {}
    for statistic in row["statistics"]:
        type_short = statistic["type_short"]
        if not type_short:
            continue
        exact = (
            row["start_ts"] is not None
            and row["end_ts"] is not None
            and statistic["start_ts"] == row["start_ts"]
            and statistic["end_ts"] == row["end_ts"]
        )
        unspecified = statistic["start_ts"] is None and statistic["end_ts"] is None
        if not exact and not unspecified:
            continue
        rank = 0 if exact else 1
        if type_short not in ranks or rank < ranks[type_short]:
            representatives[type_short] = statistic
            ranks[type_short] = rank

    if result["distance"] is None:
        distances = [
            value
            for key, value in representatives.items()
            if key.startswith("distance_") and value["sum"] is not None
        ]
        if len(distances) == 1:
            result["distance"] = distances[0]["sum"]
            result["distance_unit"] = distances[0]["unit"]

    energy = representatives.get("active_energy_burned")
    if energy is not None and energy["sum"] is not None:
        result["active_energy"] = energy["sum"]
        result["active_energy_unit"] = energy["unit"]
    heart_rate = representatives.get("heart_rate", {})
    result["average_heart_rate"] = heart_rate.get("average")
    result["maximum_heart_rate"] = heart_rate.get("maximum")
    result["heart_rate_unit"] = heart_rate.get("unit")
    return result


@router.get("/workout-types", response_model=list[WorkoutTypeSummary])
def list_workout_types(
    connection: Annotated[Connection[DatabaseRow], Depends(get_connection)],
) -> list[WorkoutTypeSummary]:
    """Discover stored activity names and counts, excluding deleted workouts."""
    rows = fetch_all(
        connection,
        """
        SELECT activity_type_short AS activity_type, count(*) AS workout_count
        FROM public.workouts
        WHERE deleted_at IS NULL
        GROUP BY activity_type_short
        ORDER BY workout_count DESC, activity_type_short ASC NULLS LAST
    """,
    )
    return [
        WorkoutTypeSummary(
            activity_type=row["activity_type"],
            activity_label=_activity_label(row["activity_type"]),
            workout_count=row["workout_count"],
        )
        for row in rows
    ]


@router.get("/workouts", response_model=WorkoutPage)
def list_workouts(
    connection: Annotated[Connection[DatabaseRow], Depends(get_connection)],
    activity_type: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    start_date: date | None = None,
    end_date: date | None = None,
    source_name: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> WorkoutPage:
    """Browse every workout type, newest first, with inclusive local-date filters."""
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(422, "start_date cannot be later than end_date")
    conditions = ["w.deleted_at IS NULL"]
    parameters: list[Any] = []
    for value, clause in (
        (activity_type, "w.activity_type_short = %s"),
        (start_date, "w.local_date >= %s"),
        (end_date, "w.local_date <= %s"),
        (source_name, "w.source_name = %s"),
    ):
        if value is not None:
            conditions.append(clause)
            parameters.append(value)
    if cursor is not None:
        try:
            cursor_ts, cursor_id = decode_workout_cursor(cursor)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if cursor_ts is None:
            conditions.append("(w.start_ts IS NULL AND w.id < %s)")
            parameters.append(cursor_id)
        else:
            conditions.append(
                "(w.start_ts < %s OR (w.start_ts = %s AND w.id < %s) OR w.start_ts IS NULL)"
            )
            parameters.extend((cursor_ts, cursor_ts, cursor_id))
    parameters.append(limit + 1)
    rows = fetch_all(
        connection, _WORKOUT_QUERY.format(conditions=" AND ".join(conditions)), parameters
    )
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit and page:
        next_cursor = encode_workout_cursor(page[-1]["start_ts"], page[-1]["workout_id"])
    return WorkoutPage(
        items=[WorkoutSummary.model_validate(_workout_summary(row)) for row in page],
        next_cursor=next_cursor,
    )


@router.get("/workouts/{workout_id}", response_model=WorkoutDetail)
def get_workout(
    connection: Annotated[Connection[DatabaseRow], Depends(get_connection)],
    workout_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
) -> WorkoutDetail:
    """Read a workout and its statistics; missing or deleted workouts return 404."""
    rows = fetch_all(
        connection,
        _WORKOUT_QUERY.format(conditions="w.deleted_at IS NULL AND w.id = %s"),
        (workout_id, 1),
    )
    if not rows:
        raise HTTPException(404, "Workout not found")
    result = _workout_summary(rows[0])
    result["statistics"] = [WorkoutStatistic.model_validate(item) for item in rows[0]["statistics"]]
    return WorkoutDetail.model_validate(result)

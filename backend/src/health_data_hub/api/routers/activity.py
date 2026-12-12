from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg import Connection

from health_data_hub.api.database import DatabaseRow, fetch_all, get_connection
from health_data_hub.api.models import ActivityDay

router = APIRouter(tags=["activity"])


@router.get("/activity/daily", response_model=list[ActivityDay])
def list_daily_activity(
    connection: Annotated[Connection[DatabaseRow], Depends(get_connection)],
    start_date: date | None = None,
    end_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=1_000)] = 90,
) -> list[ActivityDay]:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="start_date cannot be later than end_date",
        )

    conditions: list[str] = []
    parameters: list[Any] = []
    if start_date is not None:
        conditions.append("date_components >= %s")
        parameters.append(start_date)
    if end_date is not None:
        conditions.append("date_components <= %s")
        parameters.append(end_date)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    parameters.append(limit)

    rows = fetch_all(
        connection,
        f"""
        SELECT date_components AS date,
               active_energy_burned,
               active_energy_burned_goal,
               active_energy_burned_unit,
               apple_exercise_time,
               apple_exercise_time_goal,
               apple_stand_hours,
               apple_stand_hours_goal
        FROM public.activity_summaries
        {where_clause}
        ORDER BY date_components DESC
        LIMIT %s
        """,
        parameters,
    )
    return [ActivityDay.model_validate(row) for row in rows]


__all__ = ["router"]

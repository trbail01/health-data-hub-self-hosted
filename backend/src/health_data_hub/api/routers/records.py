from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg import Connection

from health_data_hub.api.database import DatabaseRow, fetch_all, get_connection
from health_data_hub.api.models import HealthRecord, HealthRecordPage, RecordTypeSummary
from health_data_hub.api.pagination import decode_record_cursor, encode_record_cursor

router = APIRouter(tags=["records"])


@router.get("/record-types", response_model=list[RecordTypeSummary])
def list_record_types(
    connection: Annotated[Connection[DatabaseRow], Depends(get_connection)],
) -> list[RecordTypeSummary]:
    rows = fetch_all(
        connection,
        """
        SELECT type,
               type_short,
               record_kind,
               record_count,
               days_recorded,
               first_record,
               latest_record
        FROM public.record_type_counts
        ORDER BY record_count DESC, type_short
        """,
    )
    return [RecordTypeSummary.model_validate(row) for row in rows]


@router.get("/records", response_model=HealthRecordPage)
def list_records(
    connection: Annotated[Connection[DatabaseRow], Depends(get_connection)],
    type_short: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    start_date: date | None = None,
    end_date: date | None = None,
    source_name: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=1_000)] = 100,
) -> HealthRecordPage:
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
    if source_name is not None:
        conditions.append("s.name = %s")
        parameters.append(source_name)
    if cursor is not None:
        try:
            cursor_id = decode_record_cursor(cursor)
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from error
        conditions.append("r.id < %s")
        parameters.append(cursor_id)

    if type_short is not None:
        # A short-name join hides the selected type's frequency from the planner.
        # For rare types that can cause a backward scan of millions of unrelated
        # records to satisfy ORDER BY/LIMIT. Resolve every matching ID (short_name
        # is not unique) so records.type_id statistics can guide the scan.
        types = fetch_all(
            connection,
            "SELECT id FROM public.record_types WHERE short_name = %s ORDER BY id",
            (type_short,),
        )
        if not types:
            return HealthRecordPage(items=[], next_cursor=None)
        conditions.append("r.type_id = ANY(%s::bigint[])")
        parameters.append([row["id"] for row in types])

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    parameters.append(limit + 1)
    rows = fetch_all(
        connection,
        f"""
        SELECT r.id,
               rt.identifier AS type,
               rt.short_name AS type_short,
               rt.kind AS record_kind,
               s.name AS source_name,
               NULLIF(s.version, '') AS source_version,
               d.name AS device_name,
               d.model AS device_model,
               d.hardware AS device_hardware,
               r.unit,
               r.creation_date,
               r.start_date,
               r.end_date,
               r.start_ts,
               r.end_ts,
               r.local_date,
               r.timezone_offset_minutes,
               r.value,
               r.value_numeric,
               r.value_short,
               r.metadata_json AS metadata
        FROM public.records AS r
        JOIN public.record_types AS rt ON rt.id = r.type_id
        LEFT JOIN public.sources AS s ON s.id = r.source_id
        LEFT JOIN public.devices AS d ON d.id = r.device_id
        {where_clause}
        ORDER BY r.id DESC
        LIMIT %s
        """,
        parameters,
        # Preserve parameter-specific planning even after repeated requests on a
        # pooled connection; a generic plan loses the type-frequency information.
        prepare=False if type_short is not None else None,
    )

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = None
    if has_more and page_rows:
        last_row = page_rows[-1]
        next_cursor = encode_record_cursor(last_row["id"])

    return HealthRecordPage(
        items=[HealthRecord.model_validate(row) for row in page_rows],
        next_cursor=next_cursor,
    )


__all__ = ["router"]

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from psycopg import Connection

from health_data_hub.api.database import DatabaseRow, fetch_all, get_connection
from health_data_hub.api.models import ImportSummary

router = APIRouter(tags=["imports"])


@router.get("/imports", response_model=list[ImportSummary])
def list_imports(
    connection: Annotated[Connection[DatabaseRow], Depends(get_connection)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[ImportSummary]:
    rows = fetch_all(
        connection,
        """
        SELECT id,
               source_size,
               imported_at,
               export_date,
               status,
               counts_json AS counts
        FROM public.imports
        ORDER BY imported_at DESC, id DESC
        LIMIT %s
        """,
        (limit,),
    )
    return [ImportSummary.model_validate(row) for row in rows]


__all__ = ["router"]

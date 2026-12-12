from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from psycopg import Connection

from health_data_hub.api.database import DatabaseRow, get_sync_connection
from health_data_hub.api.models import (
    WorkoutStatisticInput,
    WorkoutSyncAcknowledgement,
    WorkoutSyncBatch,
    WorkoutSyncInput,
)
from health_data_hub.api.running_analytics_webhook import RunningAnalyticsEvent
from health_data_hub.parsers.apple_health_helpers import short_identifier, stable_hash

router = APIRouter(tags=["synchronization"])


class BatchIdentifierConflictError(RuntimeError):
    """Raised when a client reuses a batch UUID for different content."""


def _is_running(activity_type_short: Any) -> bool:
    return isinstance(activity_type_short, str) and activity_type_short.casefold() == "running"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _canonical_workout(workout: WorkoutSyncInput) -> dict[str, Any]:
    value = workout.model_dump(mode="json")
    value["statistics"] = sorted(_json(statistic) for statistic in value["statistics"])
    return value


def _batch_hash(batch: WorkoutSyncBatch) -> str:
    workouts = sorted(
        (_canonical_workout(workout) for workout in batch.workouts),
        key=lambda workout: workout["healthkit_uuid"],
    )
    return stable_hash(
        "healthkit-sync-v1",
        str(batch.device_id),
        workouts,
        sorted(str(identifier) for identifier in batch.deleted_uuids),
    )


def _content_hash(workout: WorkoutSyncInput) -> str:
    return stable_hash("healthkit-workout-v1", _canonical_workout(workout))


def _offset_minutes(value: datetime) -> int:
    offset = value.utcoffset()
    if offset is None:  # Protected by Pydantic's AwareDatetime type.
        raise ValueError("workout timestamps must include an offset")
    return int(offset.total_seconds() // 60)


def _source_text(source: dict[str, Any], key: str) -> str | None:
    value = source.get(key)
    return value if isinstance(value, str) and value else None


def _write_statistics(
    cursor: Any,
    workout_id: int,
    healthkit_uuid: str,
    statistics: list[WorkoutStatisticInput],
) -> None:
    cursor.execute(
        "DELETE FROM public.workout_statistics WHERE workout_id = %s",
        (workout_id,),
    )
    if not statistics:
        return

    rows: list[tuple[Any, ...]] = []
    for statistic in statistics:
        canonical = statistic.model_dump(mode="json")
        start = statistic.start_date
        end = statistic.end_date
        rows.append(
            (
                stable_hash("healthkit-statistic-v1", healthkit_uuid, canonical),
                workout_id,
                statistic.type,
                short_identifier(statistic.type),
                start.isoformat() if start else None,
                end.isoformat() if end else None,
                int(start.timestamp()) if start else None,
                int(end.timestamp()) if end else None,
                statistic.average,
                statistic.minimum,
                statistic.maximum,
                statistic.sum,
                statistic.most_recent,
                statistic.unit,
                "{}",
            )
        )
    cursor.executemany(
        """
        INSERT INTO public.workout_statistics (
            statistic_hash,
            workout_id,
            type,
            type_short,
            start_date,
            end_date,
            start_ts,
            end_ts,
            average,
            minimum,
            maximum,
            sum,
            most_recent,
            unit,
            extras_json
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s::jsonb
        )
        """,
        rows,
    )


def _write_route_location(
    cursor: Any,
    workout_id: int,
    workout: WorkoutSyncInput,
) -> None:
    location = workout.route_location
    if location is None:
        return

    recorded_at = location.recorded_at or workout.start_date
    route_hash = stable_hash(
        "healthkit-representative-route-v1",
        str(workout.healthkit_uuid),
    )
    cursor.execute(
        """
        INSERT INTO public.workout_routes (
            route_hash,
            workout_id,
            source_name,
            source_version,
            start_date,
            end_date,
            start_ts,
            end_ts,
            metadata_json,
            extras_json
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, '{}'::jsonb)
        ON CONFLICT (route_hash) DO UPDATE
        SET workout_id = EXCLUDED.workout_id,
            source_name = EXCLUDED.source_name,
            source_version = EXCLUDED.source_version,
            start_date = EXCLUDED.start_date,
            end_date = EXCLUDED.end_date,
            start_ts = EXCLUDED.start_ts,
            end_ts = EXCLUDED.end_ts,
            metadata_json = EXCLUDED.metadata_json
        RETURNING id
        """,
        (
            route_hash,
            workout_id,
            _source_text(workout.source, "name"),
            _source_text(workout.source, "version"),
            workout.start_date.isoformat(),
            workout.end_date.isoformat(),
            int(workout.start_date.timestamp()),
            int(workout.end_date.timestamp()),
            _json({"representative_location_only": True, "source": "healthkit-ios"}),
        ),
    )
    route = cursor.fetchone()
    if route is None:
        raise RuntimeError("Unable to resolve synchronized workout route")
    cursor.execute(
        """
        INSERT INTO public.route_points (
            workout_route_id,
            sequence,
            latitude,
            longitude,
            recorded_at,
            recorded_ts,
            extensions_json
        ) VALUES (%s, 0, %s, %s, %s, %s, %s::jsonb)
        ON CONFLICT (workout_route_id, sequence) DO UPDATE
        SET latitude = EXCLUDED.latitude,
            longitude = EXCLUDED.longitude,
            recorded_at = EXCLUDED.recorded_at,
            recorded_ts = EXCLUDED.recorded_ts,
            extensions_json = EXCLUDED.extensions_json
        """,
        (
            int(route["id"]),
            location.latitude,
            location.longitude,
            recorded_at.isoformat(),
            int(recorded_at.timestamp()),
            _json({"representative_location_only": True}),
        ),
    )


def _upsert_workout(
    cursor: Any,
    import_id: int,
    batch: WorkoutSyncBatch,
    workout: WorkoutSyncInput,
) -> tuple[str, bool, int, bool]:
    identifier = str(workout.healthkit_uuid)
    content_hash = _content_hash(workout)
    cursor.execute(
        """
        SELECT id, sync_content_hash, deleted_at, activity_type_short
        FROM public.workouts
        WHERE healthkit_uuid = %s
        FOR UPDATE
        """,
        (identifier,),
    )
    existing = cursor.fetchone()
    reconciled_legacy = False
    if existing is None:
        cursor.execute(
            """
            SELECT id, sync_content_hash, deleted_at, activity_type_short
            FROM public.workouts
            WHERE healthkit_uuid IS NULL
              AND activity_type_short = %s
              AND start_ts = %s
              AND end_ts = %s
              AND deleted_at IS NULL
            ORDER BY id
            FOR UPDATE
            """,
            (
                short_identifier(workout.activity_type),
                int(workout.start_date.timestamp()),
                int(workout.end_date.timestamp()),
            ),
        )
        legacy_matches = list(cursor.fetchall())
        if len(legacy_matches) == 1:
            existing = legacy_matches[0]
            reconciled_legacy = True
    extras = _json({"sync_source": workout.source, "sync_device": workout.device})
    device = _json(workout.device) if workout.device else None
    values = (
        import_id,
        identifier,
        str(batch.batch_id),
        content_hash,
        workout.activity_type,
        short_identifier(workout.activity_type),
        _source_text(workout.source, "name"),
        _source_text(workout.source, "version"),
        device,
        workout.start_date.isoformat(),
        workout.end_date.isoformat(),
        int(workout.start_date.timestamp()),
        int(workout.end_date.timestamp()),
        workout.start_date.date(),
        _offset_minutes(workout.start_date),
        workout.duration_seconds,
        _json(workout.metadata),
        extras,
    )

    if existing is None:
        cursor.execute(
            """
            INSERT INTO public.workouts (
                workout_hash,
                import_id,
                healthkit_uuid,
                ingestion_source,
                client_batch_id,
                sync_content_hash,
                activity_type,
                activity_type_short,
                source_name,
                source_version,
                device,
                start_date,
                end_date,
                start_ts,
                end_ts,
                local_date,
                timezone_offset_minutes,
                duration,
                duration_unit,
                metadata_json,
                extras_json,
                deleted_at
            ) VALUES (
                %s, %s, %s, 'healthkit-ios', %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, 's', %s::jsonb, %s::jsonb, NULL
            )
            RETURNING id
            """,
            (stable_hash("healthkit-workout-identity-v1", identifier), *values),
        )
        row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Unable to resolve inserted workout")
        workout_id = int(row["id"])
        outcome = "inserted"
    elif existing["sync_content_hash"] == content_hash and existing["deleted_at"] is None:
        workout_id = int(existing["id"])
        outcome = "unchanged"
    elif reconciled_legacy:
        workout_id = int(existing["id"])
        cursor.execute(
            """
            UPDATE public.workouts
            SET healthkit_uuid = %s,
                ingestion_source = 'apple-health-xml+healthkit-ios',
                client_batch_id = %s,
                sync_content_hash = %s,
                metadata_json = COALESCE(metadata_json, '{}'::jsonb) || %s::jsonb,
                extras_json = COALESCE(extras_json, '{}'::jsonb) || %s::jsonb,
                deleted_at = NULL
            WHERE id = %s
            """,
            (
                identifier,
                str(batch.batch_id),
                content_hash,
                _json(workout.metadata),
                extras,
                workout_id,
            ),
        )
        outcome = "updated"
    else:
        workout_id = int(existing["id"])
        cursor.execute(
            """
            UPDATE public.workouts
            SET import_id = CASE
                    WHEN ingestion_source LIKE 'apple-health-xml%%' THEN import_id
                    ELSE %s
                END,
                healthkit_uuid = %s,
                ingestion_source = CASE
                    WHEN ingestion_source LIKE 'apple-health-xml%%'
                    THEN 'apple-health-xml+healthkit-ios'
                    ELSE 'healthkit-ios'
                END,
                client_batch_id = %s,
                sync_content_hash = %s,
                activity_type = %s,
                activity_type_short = %s,
                source_name = %s,
                source_version = %s,
                device = %s,
                start_date = %s,
                end_date = %s,
                start_ts = %s,
                end_ts = %s,
                local_date = %s,
                timezone_offset_minutes = %s,
                duration = %s,
                duration_unit = 's',
                metadata_json = COALESCE(metadata_json, '{}'::jsonb) || %s::jsonb,
                extras_json = COALESCE(extras_json, '{}'::jsonb) || %s::jsonb,
                deleted_at = NULL
            WHERE id = %s
            """,
            (*values, workout_id),
        )
        outcome = "updated"

    cursor.execute(
        "DELETE FROM public.healthkit_workout_tombstones WHERE healthkit_uuid = %s",
        (identifier,),
    )
    if outcome != "unchanged":
        _write_route_location(cursor, workout_id, workout)
        if not reconciled_legacy:
            _write_statistics(cursor, workout_id, identifier, workout.statistics)
    old_was_running = existing is not None and _is_running(existing.get("activity_type_short"))
    new_is_running = _is_running(short_identifier(workout.activity_type))
    affects_running = outcome != "unchanged" and (old_was_running or new_is_running)
    return outcome, affects_running, workout_id, new_is_running


def _invalidate_weather_with_changed_basis(
    cursor: Any,
    workout_id: int,
    workout_start: datetime,
    workout_end: datetime,
) -> None:
    """Invalidate weather when the interval or representative coordinate changes."""

    weather_ts = int(workout_start.timestamp()) // 3600 * 3600
    cursor.execute(
        """
        DELETE FROM public.workout_weather AS weather
        WHERE weather.workout_id = %s
          AND (
              weather.weather_ts <> %s
              OR (
                  weather.workout_summary_json <> '{}'::jsonb
                  AND (
                      weather.workout_summary_json ->> 'start_ts' IS DISTINCT FROM %s
                      OR weather.workout_summary_json ->> 'end_ts' IS DISTINCT FROM %s
                  )
              )
              OR NOT EXISTS (
                  SELECT 1
                  FROM public.workout_routes AS route
                  JOIN public.route_points AS point
                    ON point.workout_route_id = route.id
                  WHERE route.workout_id = weather.workout_id
                    AND point.latitude = weather.latitude
                    AND point.longitude = weather.longitude
              )
          )
        """,
        (workout_id, weather_ts, str(int(workout_start.timestamp())),
         str(int(workout_end.timestamp()))),
    )


def _delete_workout(
    cursor: Any,
    import_id: int,
    batch: WorkoutSyncBatch,
    identifier: str,
) -> tuple[bool, bool]:
    cursor.execute(
        """
        UPDATE public.workouts
        SET import_id = %s,
            client_batch_id = %s,
            deleted_at = CURRENT_TIMESTAMP
        WHERE healthkit_uuid = %s
          AND deleted_at IS NULL
        RETURNING id, activity_type_short
        """,
        (import_id, str(batch.batch_id), identifier),
    )
    transitioned_row = cursor.fetchone()
    transitioned = transitioned_row is not None
    cursor.execute(
        """
        INSERT INTO public.healthkit_workout_tombstones (
            healthkit_uuid, import_id, device_id, client_batch_id
        ) VALUES (%s, %s, %s, %s)
        ON CONFLICT (healthkit_uuid) DO NOTHING
        RETURNING healthkit_uuid
        """,
        (identifier, import_id, str(batch.device_id), str(batch.batch_id)),
    )
    counted = transitioned or cursor.fetchone() is not None
    affects_running = transitioned and _is_running(transitioned_row.get("activity_type_short"))
    return counted, affects_running


def sync_workout_batch(
    connection: Connection[DatabaseRow],
    batch: WorkoutSyncBatch,
    *,
    weather_provider: str | None = None,
) -> WorkoutSyncAcknowledgement:
    """Commit one retry-safe HealthKit batch in a single database transaction."""

    batch_hash = _batch_hash(batch)
    canonical_size = len(_json(batch.model_dump(mode="json")).encode("utf-8"))
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO public.imports (
                source_path,
                source_size,
                filename,
                parser_version,
                imported_at,
                status,
                ingestion_source,
                client_batch_id,
                client_device_id,
                client_batch_hash
            ) VALUES (%s, %s, NULL, 'healthkit-sync-v1', CURRENT_TIMESTAMP,
                      'processing', 'healthkit-ios', %s, %s, %s)
            ON CONFLICT (client_batch_id) WHERE client_batch_id IS NOT NULL DO NOTHING
            RETURNING id
            """,
            (
                f"healthkit-sync://{batch.device_id}/{batch.batch_id}",
                canonical_size,
                str(batch.batch_id),
                str(batch.device_id),
                batch_hash,
            ),
        )
        inserted_import = cursor.fetchone()
        if inserted_import is None:
            cursor.execute(
                """
                SELECT id, status, client_batch_hash, counts_json
                FROM public.imports
                WHERE client_batch_id = %s
                FOR UPDATE
                """,
                (str(batch.batch_id),),
            )
            existing_import = cursor.fetchone()
            if existing_import is None or existing_import["client_batch_hash"] != batch_hash:
                raise BatchIdentifierConflictError(
                    "batch_id has already been used for different content"
                )
            counts = existing_import["counts_json"] or {}
            return WorkoutSyncAcknowledgement(
                batch_id=batch.batch_id,
                status="committed",
                inserted=int(counts.get("inserted", 0)),
                updated=int(counts.get("updated", 0)),
                unchanged=int(counts.get("unchanged", 0)),
                deleted=int(counts.get("deleted", 0)),
            )

        import_id = int(inserted_import["id"])
        counts = {"inserted": 0, "updated": 0, "unchanged": 0, "deleted": 0}
        running_counts = {"inserted": 0, "updated": 0, "deleted": 0}
        running_weather_workout_ids: set[int] = set()
        identifiers = {str(workout.healthkit_uuid) for workout in batch.workouts}
        identifiers.update(str(identifier) for identifier in batch.deleted_uuids)
        for identifier in sorted(identifiers):
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (identifier,),
            )
        for workout in batch.workouts:
            outcome, affects_running, workout_id, new_is_running = _upsert_workout(
                cursor,
                import_id,
                batch,
                workout,
            )
            counts[outcome] += 1
            if affects_running:
                running_counts[outcome] += 1
            if weather_provider is not None and new_is_running:
                running_weather_workout_ids.add(workout_id)
                if outcome == "updated":
                    _invalidate_weather_with_changed_basis(
                        cursor,
                        workout_id,
                        workout.start_date,
                        workout.end_date,
                    )
        for deleted_identifier in batch.deleted_uuids:
            counted, affects_running = _delete_workout(
                cursor,
                import_id,
                batch,
                str(deleted_identifier),
            )
            if counted:
                counts["deleted"] += 1
            if affects_running:
                running_counts["deleted"] += 1

        cursor.execute(
            """
            UPDATE public.imports
            SET status = 'committed',
                completed_at = CURRENT_TIMESTAMP,
                counts_json = %s::jsonb
            WHERE id = %s
            """,
            (_json(counts), import_id),
        )

    return WorkoutSyncAcknowledgement(
        batch_id=batch.batch_id,
        status="committed",
        running_inserted=running_counts["inserted"],
        running_updated=running_counts["updated"],
        running_deleted=running_counts["deleted"],
        running_weather_workout_ids=tuple(sorted(running_weather_workout_ids)),
        **counts,
    )


@router.post("/workouts", response_model=WorkoutSyncAcknowledgement)
def sync_workouts(
    batch: WorkoutSyncBatch,
    request: Request,
    background_tasks: BackgroundTasks,
    connection: Annotated[Connection[DatabaseRow], Depends(get_sync_connection)],
) -> WorkoutSyncAcknowledgement:
    try:
        settings = request.app.state.settings
        if settings.weather_enrichment_enabled:
            acknowledgement = sync_workout_batch(
                connection,
                batch,
                weather_provider=settings.weather_provider,
            )
        else:
            acknowledgement = sync_workout_batch(connection, batch)
    except BatchIdentifierConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error

    running_upserts = acknowledgement.running_inserted + acknowledgement.running_updated
    changed_count = running_upserts + acknowledgement.running_deleted
    event: RunningAnalyticsEvent | None = None
    if changed_count:
        if running_upserts and acknowledgement.running_deleted:
            change_type = "mixed"
        elif acknowledgement.running_deleted:
            change_type = "delete"
        else:
            change_type = "upsert"
        event = RunningAnalyticsEvent.create(
            change_type=change_type,
            changed_count=changed_count,
        )
    if event is not None or acknowledgement.running_weather_workout_ids:
        # The transaction has already exited successfully. Weather retrieval and
        # notification occur after the response and cannot roll back an
        # acknowledged HealthKit batch.
        background_tasks.add_task(
            request.app.state.post_commit_workout_processor.run,
            acknowledgement.running_weather_workout_ids,
            event,
        )
    return acknowledgement


__all__ = ["BatchIdentifierConflictError", "router", "sync_workout_batch"]

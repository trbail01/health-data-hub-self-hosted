from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date
from importlib import import_module
from typing import Any, Self

from health_data_hub.database.weather_summary import summary_update_sql
from health_data_hub.models.apple_health import (
    ActivitySummary,
    ClinicalRecord,
    CompletedImport,
    Correlation,
    ExportMetadata,
    HealthRecord,
    ImportDetails,
    RecordMetadata,
    RoutePoint,
    UnhandledElement,
    Workout,
)
from health_data_hub.models.weather import (
    WeatherEnrichmentCandidate,
    WeatherObservation,
)
from health_data_hub.parsers.apple_health_helpers import (
    json_or_none,
    parse_device,
    record_kind,
    short_identifier,
)


class _LookupCache:
    def __init__(self, connection: Any) -> None:
        self.connection = connection
        self.type_ids: dict[str, int] = {}
        self.source_ids: dict[tuple[str, str], int] = {}
        self.device_ids: dict[str, int] = {}

    def get_type_id(self, identifier: str) -> int:
        cached = self.type_ids.get(identifier)
        if cached is not None:
            return cached
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO record_types (identifier, short_name, kind)
                VALUES (%s, %s, %s)
                ON CONFLICT (identifier) DO UPDATE
                SET short_name = EXCLUDED.short_name
                RETURNING id
                """,
                (identifier, short_identifier(identifier), record_kind(identifier)),
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError(f"Unable to resolve record type: {identifier}")
        resolved = int(row["id"])
        self.type_ids[identifier] = resolved
        return resolved

    def get_source_id(self, name: str | None, version: str | None) -> int | None:
        if not name:
            return None
        key = (name, version or "")
        cached = self.source_ids.get(key)
        if cached is not None:
            return cached
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO sources (name, version)
                VALUES (%s, %s)
                ON CONFLICT (name, version) DO UPDATE
                SET version = EXCLUDED.version
                RETURNING id
                """,
                key,
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError(f"Unable to resolve source: {key}")
        resolved = int(row["id"])
        self.source_ids[key] = resolved
        return resolved

    def get_device_id(self, raw_device: str | None) -> int | None:
        if not raw_device:
            return None
        cached = self.device_ids.get(raw_device)
        if cached is not None:
            return cached
        fields = parse_device(raw_device)
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO devices (
                    raw_device,
                    name,
                    manufacturer,
                    model,
                    hardware,
                    software,
                    local_identifier,
                    udi_device_identifier
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (raw_device) DO UPDATE
                SET raw_device = EXCLUDED.raw_device
                RETURNING id
                """,
                (
                    raw_device,
                    fields["name"],
                    fields["manufacturer"],
                    fields["model"],
                    fields["hardware"],
                    fields["software"],
                    fields["localIdentifier"],
                    fields["UDIDeviceIdentifier"],
                ),
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Unable to resolve device")
        resolved = int(row["id"])
        self.device_ids[raw_device] = resolved
        return resolved


def _load_psycopg() -> tuple[Any, Any]:
    try:
        psycopg = import_module("psycopg")
        rows = import_module("psycopg.rows")
    except ImportError as error:
        raise RuntimeError(
            "PostgreSQL support requires the optional psycopg dependency. Install with .[postgres]."
        ) from error
    return psycopg, rows.dict_row


class PostgresSchemaNotInitializedError(RuntimeError):
    """The runtime database has not been provisioned by an administrator."""


_REQUIRED_TABLES = (
    "imports",
    "export_metadata",
    "record_types",
    "sources",
    "devices",
    "correlations",
    "records",
    "record_metadata",
    "workouts",
    "workout_statistics",
    "healthkit_workout_tombstones",
    "workout_events",
    "workout_routes",
    "workout_activities",
    "route_points",
    "workout_weather",
    "activity_summaries",
    "clinical_records",
    "unhandled_elements",
)


class PostgresHealthDataStore:
    """Psycopg-backed implementation of the Apple Health storage contract."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.connection: Any | None = None
        self._cache: _LookupCache | None = None

    def __enter__(self) -> Self:
        self.initialize()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def initialize(self) -> None:
        """Connect to an existing schema without running database DDL."""

        if self.connection is not None:
            return
        psycopg, dict_row = _load_psycopg()
        connection = psycopg.connect(self.database_url, row_factory=dict_row)
        try:
            # Finish this read-only check before opening any ingestion transaction.
            # Resolve tables through the connection's search_path, as runtime SQL does.
            with connection.transaction(), connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT table_name
                    FROM unnest(%s::text[]) AS required(table_name)
                    WHERE to_regclass(table_name) IS NULL
                    """,
                    (list(_REQUIRED_TABLES),),
                )
                missing = [row["table_name"] for row in cursor.fetchall()]
                if missing:
                    raise PostgresSchemaNotInitializedError(
                        "Health Data Hub PostgreSQL schema is not initialized or is incomplete. "
                        "Run healthhub-db init and any required deployment migrations before "
                        "starting the service. Missing tables: " + ", ".join(missing)
                    )
        except BaseException:
            connection.close()
            raise
        self.connection = connection
        self._cache = _LookupCache(connection)

    def _require_connection(self) -> Any:
        if self.connection is None:
            raise RuntimeError("Store is not initialized")
        return self.connection

    def _require_cache(self) -> _LookupCache:
        if self._cache is None:
            raise RuntimeError("Store is not initialized")
        return self._cache

    @staticmethod
    def _record_metadata_rows(
        metadata: Sequence[RecordMetadata],
        record_hash: str,
    ) -> list[tuple]:
        return [
            (record_hash, item.key, item.value, item.value_numeric)
            for item in metadata
        ]

    def begin_import(self, details: ImportDetails) -> int:
        with self._require_connection().cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO imports (
                    source_path,
                    source_size,
                    imported_at,
                    status,
                    filename,
                    file_sha256,
                    parser_version
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    details.source_path,
                    details.source_size,
                    details.imported_at,
                    details.status,
                    details.filename,
                    details.file_sha256,
                    details.parser_version,
                ),
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Unable to create import record")
        return int(row["id"])

    def find_completed_import(self, file_sha256: str) -> CompletedImport | None:
        with self._require_connection().cursor() as cursor:
            cursor.execute(
                """
                SELECT id, imported_at, completed_at, file_sha256
                FROM imports
                WHERE file_sha256 = %s
                  AND status IN ('complete', 'completed', 'SUCCESS')
                ORDER BY completed_at DESC NULLS LAST, id DESC
                LIMIT 1
                """,
                (file_sha256,),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return CompletedImport(
            import_id=int(row["id"]),
            imported_at=str(row["imported_at"]),
            completed_at=(
                str(row["completed_at"]) if row["completed_at"] is not None else None
            ),
            file_sha256=str(row["file_sha256"]),
        )

    def write_export_metadata(
        self,
        import_id: int | str,
        metadata: ExportMetadata,
    ) -> int:
        rows = [(import_id, key, value) for key, value in metadata.entries.items()]
        if not rows:
            return 0
        with self._require_connection().cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO export_metadata (import_id, key, value)
                VALUES (%s, %s, %s)
                ON CONFLICT (import_id, key) DO UPDATE
                SET value = EXCLUDED.value
                """,
                rows,
            )
        return len(rows)

    def _record_rows(
        self,
        import_id: int | str,
        records: Sequence[HealthRecord],
        correlation_id: int | None = None,
    ) -> tuple[list[tuple], list[tuple]]:
        cache = self._require_cache()
        record_rows: list[tuple] = []
        metadata_rows: list[tuple] = []
        for record in records:
            record_rows.append(
                (
                    record.record_hash,
                    import_id,
                    cache.get_type_id(record.type_identifier),
                    cache.get_source_id(record.source_name, record.source_version),
                    cache.get_device_id(record.device),
                    record.unit,
                    record.creation_date,
                    record.start_date,
                    record.end_date,
                    record.creation_ts,
                    record.start_ts,
                    record.end_ts,
                    record.local_date,
                    record.timezone_offset_minutes,
                    record.value,
                    record.value_numeric,
                    record.value_short,
                    json_or_none({item.key: item.value for item in record.metadata}),
                    json_or_none(record.extra_attributes),
                    correlation_id,
                )
            )
            metadata_rows.extend(
                self._record_metadata_rows(record.metadata, record.record_hash)
            )
        return record_rows, metadata_rows

    def write_records(
        self,
        import_id: int | str,
        records: Sequence[HealthRecord],
    ) -> int:
        if not records:
            return 0
        connection = self._require_connection()
        record_rows, metadata_rows = self._record_rows(import_id, records)
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO records (
                    record_hash,
                    import_id,
                    type_id,
                    source_id,
                    device_id,
                    unit,
                    creation_date,
                    start_date,
                    end_date,
                    creation_ts,
                    start_ts,
                    end_ts,
                    local_date,
                    timezone_offset_minutes,
                    value,
                    value_numeric,
                    value_short,
                    metadata_json,
                    extras_json,
                    correlation_id
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s::jsonb,
                    %s::jsonb, %s
                )
                ON CONFLICT (record_hash) DO NOTHING
                """,
                record_rows,
            )
            if metadata_rows:
                cursor.executemany(
                    """
                    INSERT INTO record_metadata (
                        record_hash,
                        key,
                        value,
                        value_numeric
                    ) VALUES (%s, %s, %s, %s)
                    ON CONFLICT (record_hash, key) DO NOTHING
                    """,
                    metadata_rows,
                )
        return len(records)

    def write_correlation(
        self,
        import_id: int | str,
        correlation: Correlation,
    ) -> int:
        connection = self._require_connection()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO correlations (
                    correlation_hash,
                    import_id,
                    type,
                    type_short,
                    source_name,
                    source_version,
                    device,
                    creation_date,
                    start_date,
                    end_date,
                    creation_ts,
                    start_ts,
                    end_ts,
                    local_date,
                    timezone_offset_minutes,
                    metadata_json,
                    extras_json
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb
                )
                ON CONFLICT (correlation_hash) DO UPDATE
                SET correlation_hash = EXCLUDED.correlation_hash
                RETURNING id
                """,
                (
                    correlation.correlation_hash,
                    import_id,
                    correlation.type_identifier,
                    correlation.type_short,
                    correlation.source_name,
                    correlation.source_version,
                    correlation.device,
                    correlation.creation_date,
                    correlation.start_date,
                    correlation.end_date,
                    correlation.creation_ts,
                    correlation.start_ts,
                    correlation.end_ts,
                    correlation.local_date,
                    correlation.timezone_offset_minutes,
                    json_or_none({item.key: item.value for item in correlation.metadata}),
                    json_or_none(correlation.extra_attributes),
                ),
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Unable to resolve correlation")
        correlation_id = int(row["id"])
        record_rows, metadata_rows = self._record_rows(
            import_id,
            correlation.records,
            correlation_id=correlation_id,
        )
        with connection.cursor() as cursor:
            if record_rows:
                cursor.executemany(
                    """
                    INSERT INTO records (
                        record_hash,
                        import_id,
                        type_id,
                        source_id,
                        device_id,
                        unit,
                        creation_date,
                        start_date,
                        end_date,
                        creation_ts,
                        start_ts,
                        end_ts,
                        local_date,
                        timezone_offset_minutes,
                        value,
                        value_numeric,
                        value_short,
                        metadata_json,
                        extras_json,
                        correlation_id
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s::jsonb,
                        %s::jsonb, %s
                    )
                    ON CONFLICT (record_hash) DO NOTHING
                    """,
                    record_rows,
                )
            if metadata_rows:
                cursor.executemany(
                    """
                    INSERT INTO record_metadata (
                        record_hash,
                        key,
                        value,
                        value_numeric
                    ) VALUES (%s, %s, %s, %s)
                    ON CONFLICT (record_hash, key) DO NOTHING
                    """,
                    metadata_rows,
                )
        return 1

    def write_workout(self, import_id: int | str, workout: Workout) -> int:
        connection = self._require_connection()
        metadata_json = json_or_none({item.key: item.value for item in workout.metadata})
        extras_json = json_or_none(workout.extra_attributes)
        matched_healthkit_workout = False
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM workouts
                WHERE healthkit_uuid IS NOT NULL
                  AND activity_type_short = %s
                  AND start_ts = %s
                  AND end_ts = %s
                  AND deleted_at IS NULL
                ORDER BY id
                FOR UPDATE
                """,
                (
                    workout.activity_type_short,
                    workout.start_ts,
                    workout.end_ts,
                ),
            )
            healthkit_matches = list(cursor.fetchall())
            if len(healthkit_matches) == 1:
                matched_healthkit_workout = True
                cursor.execute(
                    """
                    UPDATE workouts
                    SET workout_hash = %s,
                        import_id = %s,
                        ingestion_source = 'apple-health-xml+healthkit-ios',
                        activity_type = %s,
                        activity_type_short = %s,
                        source_name = %s,
                        source_version = %s,
                        device = %s,
                        creation_date = %s,
                        start_date = %s,
                        end_date = %s,
                        creation_ts = %s,
                        start_ts = %s,
                        end_ts = %s,
                        local_date = %s,
                        timezone_offset_minutes = %s,
                        duration = %s,
                        duration_unit = %s,
                        total_distance = %s,
                        total_distance_unit = %s,
                        total_energy_burned = %s,
                        total_energy_burned_unit = %s,
                        metadata_json = COALESCE(metadata_json, '{}'::jsonb)
                            || COALESCE(%s::jsonb, '{}'::jsonb),
                        extras_json = COALESCE(extras_json, '{}'::jsonb)
                            || COALESCE(%s::jsonb, '{}'::jsonb)
                    WHERE id = %s
                    RETURNING id
                    """,
                    (
                        workout.workout_hash,
                        import_id,
                        workout.activity_type,
                        workout.activity_type_short,
                        workout.source_name,
                        workout.source_version,
                        workout.device,
                        workout.creation_date,
                        workout.start_date,
                        workout.end_date,
                        workout.creation_ts,
                        workout.start_ts,
                        workout.end_ts,
                        workout.local_date,
                        workout.timezone_offset_minutes,
                        workout.duration,
                        workout.duration_unit,
                        workout.total_distance,
                        workout.total_distance_unit,
                        workout.total_energy_burned,
                        workout.total_energy_burned_unit,
                        metadata_json,
                        extras_json,
                        int(healthkit_matches[0]["id"]),
                    ),
                )
            else:
                cursor.execute(
                    """
                    INSERT INTO workouts (
                        workout_hash,
                        import_id,
                        activity_type,
                        activity_type_short,
                        source_name,
                        source_version,
                        device,
                        creation_date,
                        start_date,
                        end_date,
                        creation_ts,
                        start_ts,
                        end_ts,
                        local_date,
                        timezone_offset_minutes,
                        duration,
                        duration_unit,
                        total_distance,
                        total_distance_unit,
                        total_energy_burned,
                        total_energy_burned_unit,
                        metadata_json,
                        extras_json
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s::jsonb, %s::jsonb
                    )
                    ON CONFLICT (workout_hash) DO UPDATE
                    SET workout_hash = EXCLUDED.workout_hash
                    RETURNING id
                    """,
                    (
                        workout.workout_hash,
                        import_id,
                        workout.activity_type,
                        workout.activity_type_short,
                        workout.source_name,
                        workout.source_version,
                        workout.device,
                        workout.creation_date,
                        workout.start_date,
                        workout.end_date,
                        workout.creation_ts,
                        workout.start_ts,
                        workout.end_ts,
                        workout.local_date,
                        workout.timezone_offset_minutes,
                        workout.duration,
                        workout.duration_unit,
                        workout.total_distance,
                        workout.total_distance_unit,
                        workout.total_energy_burned,
                        workout.total_energy_burned_unit,
                        metadata_json,
                        extras_json,
                    ),
                )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError("Unable to resolve workout")
        workout_id = int(row["id"])
        with connection.cursor() as cursor:
            if matched_healthkit_workout:
                cursor.execute(
                    "DELETE FROM workout_statistics WHERE workout_id = %s",
                    (workout_id,),
                )
            if workout.statistics:
                cursor.executemany(
                    """
                    INSERT INTO workout_statistics (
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
                    ON CONFLICT (statistic_hash) DO NOTHING
                    """,
                    [
                        (
                            item.statistic_hash,
                            workout_id,
                            item.type_identifier,
                            item.type_short,
                            item.start_date,
                            item.end_date,
                            item.start_ts,
                            item.end_ts,
                            item.average,
                            item.minimum,
                            item.maximum,
                            item.sum,
                            item.most_recent,
                            item.unit,
                            json_or_none(item.extra_attributes),
                        )
                        for item in workout.statistics
                    ],
                )
            if workout.events:
                cursor.executemany(
                    """
                    INSERT INTO workout_events (
                        event_hash,
                        workout_id,
                        type,
                        type_short,
                        event_date,
                        event_ts,
                        duration,
                        duration_unit,
                        metadata_json,
                        extras_json
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb
                    )
                    ON CONFLICT (event_hash) DO NOTHING
                    """,
                    [
                        (
                            item.event_hash,
                            workout_id,
                            item.type_identifier,
                            item.type_short,
                            item.event_date,
                            item.event_ts,
                            item.duration,
                            item.duration_unit,
                            json_or_none({meta.key: meta.value for meta in item.metadata}),
                            json_or_none(item.extra_attributes),
                        )
                        for item in workout.events
                    ],
                )
            if workout.routes:
                cursor.executemany(
                    """
                    INSERT INTO workout_routes (
                        route_hash,
                        workout_id,
                        source_name,
                        source_version,
                        creation_date,
                        start_date,
                        end_date,
                        creation_ts,
                        start_ts,
                        end_ts,
                        file_path,
                        metadata_json,
                        extras_json
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s::jsonb, %s::jsonb
                    )
                    ON CONFLICT (route_hash) DO NOTHING
                    """,
                    [
                        (
                            item.route_hash,
                            workout_id,
                            item.source_name,
                            item.source_version,
                            item.creation_date,
                            item.start_date,
                            item.end_date,
                            item.creation_ts,
                            item.start_ts,
                            item.end_ts,
                            item.file_path,
                            json_or_none({meta.key: meta.value for meta in item.metadata}),
                            json_or_none(item.extra_attributes),
                        )
                        for item in workout.routes
                    ],
                )
            if workout.activities:
                cursor.executemany(
                    """
                    INSERT INTO workout_activities (
                        activity_hash,
                        workout_id,
                        activity_type,
                        activity_type_short,
                        start_date,
                        end_date,
                        start_ts,
                        end_ts,
                        duration,
                        duration_unit,
                        total_distance,
                        total_distance_unit,
                        total_energy_burned,
                        total_energy_burned_unit,
                        metadata_json,
                        extras_json
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s::jsonb, %s::jsonb
                    )
                    ON CONFLICT (activity_hash) DO NOTHING
                    """,
                    [
                        (
                            item.activity_hash,
                            workout_id,
                            item.activity_type,
                            item.activity_type_short,
                            item.start_date,
                            item.end_date,
                            item.start_ts,
                            item.end_ts,
                            item.duration,
                            item.duration_unit,
                            item.total_distance,
                            item.total_distance_unit,
                            item.total_energy_burned,
                            item.total_energy_burned_unit,
                            json_or_none({meta.key: meta.value for meta in item.metadata}),
                            json_or_none(item.extra_attributes),
                        )
                        for item in workout.activities
                    ],
                )
        return 1

    def write_activity_summary(
        self,
        import_id: int | str,
        summary: ActivitySummary,
    ) -> int:
        with self._require_connection().cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO activity_summaries (
                    summary_hash,
                    import_id,
                    date_components,
                    active_energy_burned,
                    active_energy_burned_goal,
                    active_energy_burned_unit,
                    apple_exercise_time,
                    apple_exercise_time_goal,
                    apple_stand_hours,
                    apple_stand_hours_goal,
                    extras_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (date_components) DO UPDATE
                SET summary_hash = EXCLUDED.summary_hash,
                    import_id = EXCLUDED.import_id,
                    active_energy_burned = EXCLUDED.active_energy_burned,
                    active_energy_burned_goal = EXCLUDED.active_energy_burned_goal,
                    active_energy_burned_unit = EXCLUDED.active_energy_burned_unit,
                    apple_exercise_time = EXCLUDED.apple_exercise_time,
                    apple_exercise_time_goal = EXCLUDED.apple_exercise_time_goal,
                    apple_stand_hours = EXCLUDED.apple_stand_hours,
                    apple_stand_hours_goal = EXCLUDED.apple_stand_hours_goal,
                    extras_json = EXCLUDED.extras_json
                """,
                (
                    summary.summary_hash,
                    import_id,
                    summary.date_components,
                    summary.active_energy_burned,
                    summary.active_energy_burned_goal,
                    summary.active_energy_burned_unit,
                    summary.apple_exercise_time,
                    summary.apple_exercise_time_goal,
                    summary.apple_stand_hours,
                    summary.apple_stand_hours_goal,
                    json_or_none(summary.extra_attributes),
                ),
            )
        return 1

    def write_clinical_record(
        self,
        import_id: int | str,
        record: ClinicalRecord,
    ) -> int:
        with self._require_connection().cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO clinical_records (
                    clinical_hash,
                    import_id,
                    type,
                    type_short,
                    identifier,
                    source_name,
                    source_url,
                    fhir_version,
                    received_date,
                    received_ts,
                    resource_file_path,
                    attributes_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (clinical_hash) DO NOTHING
                """,
                (
                    record.clinical_hash,
                    import_id,
                    record.type_identifier,
                    record.type_short,
                    record.identifier,
                    record.source_name,
                    record.source_url,
                    record.fhir_version,
                    record.received_date,
                    record.received_ts,
                    record.resource_file_path,
                    json_or_none(record.attributes),
                ),
            )
        return 1

    def write_unhandled_element(
        self,
        import_id: int | str,
        element: UnhandledElement,
    ) -> int:
        with self._require_connection().cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO unhandled_elements (
                    element_hash,
                    import_id,
                    tag,
                    attributes_json,
                    child_tags_json
                ) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
                ON CONFLICT (element_hash) DO NOTHING
                """,
                (
                    element.element_hash,
                    import_id,
                    element.tag,
                    json_or_none(element.attributes),
                    json_or_none(element.child_tags),
                ),
            )
        return 1

    def write_route_points(
        self,
        route_hash: str,
        points: Sequence[RoutePoint],
    ) -> int:
        if not points:
            return 0
        connection = self._require_connection()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM workout_routes WHERE route_hash = %s",
                (route_hash,),
            )
            row = cursor.fetchone()
        if row is None:
            raise RuntimeError(f"Unable to resolve workout route: {route_hash}")
        workout_route_id = int(row["id"])
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO route_points (
                    workout_route_id,
                    sequence,
                    latitude,
                    longitude,
                    elevation,
                    recorded_at,
                    recorded_ts,
                    extensions_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (workout_route_id, sequence) DO NOTHING
                """,
                [
                    (
                        workout_route_id,
                        point.sequence,
                        point.latitude,
                        point.longitude,
                        point.elevation,
                        point.recorded_at,
                        point.recorded_ts,
                        json_or_none(point.extensions),
                    )
                    for point in points
                ],
            )
        return len(points)

    def list_weather_candidates(
        self,
        provider: str,
        *,
        workout_ids: Sequence[int] | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        import_id: int | str | None = None,
        missing_only: bool = True,
        limit: int | None = None,
    ) -> list[WeatherEnrichmentCandidate]:
        """Return filtered workouts and a deterministic representative route point."""

        if not provider.strip():
            raise ValueError("Weather provider must not be empty")
        if limit is not None and limit < 0:
            raise ValueError("Weather candidate limit must not be negative")
        if workout_ids is not None and not workout_ids:
            return []

        conditions: list[str] = []
        parameters: list[object] = []
        if missing_only:
            conditions.append(
                """
                (
                    NOT EXISTS (
                        SELECT 1
                        FROM workout_weather AS existing_weather
                        WHERE existing_weather.workout_id = w.id
                          AND existing_weather.provider = %s
                    )
                    OR EXISTS (
                        SELECT 1
                        FROM workout_weather AS provisional_weather
                        WHERE provisional_weather.workout_id = w.id
                          AND provisional_weather.provider = %s
                          AND provisional_weather.provider_metadata_json
                              @> '{"provisional": true}'::jsonb
                          AND jsonb_typeof(
                              provisional_weather.provider_metadata_json
                                  -> 'refresh_after_ts'
                          ) = 'number'
                          AND (
                              provisional_weather.provider_metadata_json
                                  ->> 'refresh_after_ts'
                          )::bigint <= EXTRACT(EPOCH FROM CURRENT_TIMESTAMP)::bigint
                    )
                )
                """
            )
            parameters.extend((provider, provider))
        if workout_ids is not None:
            placeholders = ", ".join("%s" for _ in workout_ids)
            conditions.append(f"w.id IN ({placeholders})")
            parameters.extend(workout_ids)
        if start_date is not None:
            conditions.append("w.local_date >= %s")
            parameters.append(start_date)
        if end_date is not None:
            conditions.append("w.local_date <= %s")
            parameters.append(end_date)
        if import_id is not None:
            conditions.append("w.import_id = %s")
            parameters.append(import_id)
        if limit is not None and workout_ids is None:
            # Bounded background scans should spend their slots only on rows
            # that can call the provider now. This stores no permanent skip
            # state, so a later route or timestamp update makes the workout
            # eligible on the next timer run.
            conditions.append("w.start_ts IS NOT NULL")
            conditions.append(
                """
                EXISTS (
                    SELECT 1
                    FROM workout_routes AS candidate_route
                    JOIN route_points AS candidate_point
                      ON candidate_point.workout_route_id = candidate_route.id
                    WHERE candidate_route.workout_id = w.id
                      AND candidate_point.latitude BETWEEN -90.0 AND 90.0
                      AND candidate_point.longitude BETWEEN -180.0 AND 180.0
                )
                """
            )

        where_clause = ""
        if conditions:
            where_clause = "WHERE " + " AND ".join(f"({condition})" for condition in conditions)
        limit_clause = ""
        if limit is not None:
            limit_clause = """
                    ORDER BY
                        CASE
                            WHEN w.start_ts IS NOT NULL
                             AND EXISTS (
                                 SELECT 1
                                 FROM workout_routes AS eligible_route
                                 JOIN route_points AS eligible_point
                                   ON eligible_point.workout_route_id = eligible_route.id
                                 WHERE eligible_route.workout_id = w.id
                                   AND eligible_point.latitude BETWEEN -90.0 AND 90.0
                                   AND eligible_point.longitude BETWEEN -180.0 AND 180.0
                             )
                            THEN 0
                            ELSE 1
                        END,
                        CASE WHEN w.start_ts IS NULL THEN 1 ELSE 0 END,
                        w.start_ts,
                        w.id
                    LIMIT %s
            """
            parameters.append(limit)

        with self._require_connection().cursor() as cursor:
            cursor.execute(
                f"""
                WITH filtered_workouts AS (
                    SELECT w.id, w.start_ts, w.end_ts
                    FROM workouts AS w
                    {where_clause}
                    {limit_clause}
                ),
                ranked_points AS (
                    SELECT
                        filtered_workouts.id AS workout_id,
                        route_points.latitude,
                        route_points.longitude,
                        ROW_NUMBER() OVER (
                            PARTITION BY filtered_workouts.id
                            ORDER BY
                                CASE
                                    WHEN filtered_workouts.start_ts IS NOT NULL
                                         AND route_points.recorded_ts IS NOT NULL
                                    THEN 0
                                    ELSE 1
                                END,
                                CASE
                                    WHEN filtered_workouts.start_ts IS NOT NULL
                                         AND route_points.recorded_ts IS NOT NULL
                                    THEN ABS(route_points.recorded_ts - filtered_workouts.start_ts)
                                    ELSE 0
                                END,
                                workout_routes.id,
                                route_points.sequence
                        ) AS point_rank
                    FROM filtered_workouts
                    JOIN workout_routes
                      ON workout_routes.workout_id = filtered_workouts.id
                    JOIN route_points
                      ON route_points.workout_route_id = workout_routes.id
                    WHERE route_points.latitude BETWEEN -90.0 AND 90.0
                      AND route_points.longitude BETWEEN -180.0 AND 180.0
                )
                SELECT
                    filtered_workouts.id AS workout_id,
                    filtered_workouts.start_ts,
                    filtered_workouts.end_ts,
                    ranked_points.latitude,
                    ranked_points.longitude
                FROM filtered_workouts
                LEFT JOIN ranked_points
                  ON ranked_points.workout_id = filtered_workouts.id
                 AND ranked_points.point_rank = 1
                ORDER BY
                    CASE
                        WHEN filtered_workouts.start_ts IS NULL
                          OR ranked_points.latitude IS NULL
                          OR ranked_points.longitude IS NULL
                        THEN 1
                        ELSE 0
                    END,
                    CASE WHEN filtered_workouts.start_ts IS NULL THEN 1 ELSE 0 END,
                    filtered_workouts.start_ts,
                    filtered_workouts.id
                """,
                parameters,
            )
            rows = cursor.fetchall()
        return [
            WeatherEnrichmentCandidate(
                workout_id=int(row["workout_id"]),
                end_ts=int(row["end_ts"]) if row.get("end_ts") is not None else None,
                start_ts=int(row["start_ts"]) if row["start_ts"] is not None else None,
                latitude=float(row["latitude"]) if row["latitude"] is not None else None,
                longitude=float(row["longitude"]) if row["longitude"] is not None else None,
            )
            for row in rows
        ]

    def write_workout_weather(
        self,
        workout_id: int,
        latitude: float,
        longitude: float,
        observation: WeatherObservation,
        *,
        force: bool = False,
    ) -> bool:
        """Insert a provider observation, optionally replacing its normalized values."""

        conflict_where = """
            WHERE workout_weather.provider_metadata_json @> '{"provisional": true}'::jsonb
              AND NOT (
                  EXCLUDED.provider_metadata_json @> '{"provisional": true}'::jsonb
              )
        """
        if force:
            conflict_where = ""
        conflict_clause = f"""
                ON CONFLICT (workout_id, provider) DO UPDATE SET
                    weather_timestamp = EXCLUDED.weather_timestamp,
                    weather_ts = EXCLUDED.weather_ts,
                    latitude = EXCLUDED.latitude,
                    longitude = EXCLUDED.longitude,
                    temperature = EXCLUDED.temperature,
                    temperature_unit = EXCLUDED.temperature_unit,
                    apparent_temperature = EXCLUDED.apparent_temperature,
                    apparent_temperature_unit = EXCLUDED.apparent_temperature_unit,
                    humidity = EXCLUDED.humidity,
                    humidity_unit = EXCLUDED.humidity_unit,
                    wind_speed = EXCLUDED.wind_speed,
                    wind_speed_unit = EXCLUDED.wind_speed_unit,
                    wind_direction = EXCLUDED.wind_direction,
                    wind_direction_unit = EXCLUDED.wind_direction_unit,
                    wind_gusts = EXCLUDED.wind_gusts,
                    wind_gusts_unit = EXCLUDED.wind_gusts_unit,
                    precipitation = EXCLUDED.precipitation,
                    precipitation_unit = EXCLUDED.precipitation_unit,
                    weather_code = EXCLUDED.weather_code,
                    workout_summary_json = {summary_update_sql("postgres")},
                    provider_metadata_json = EXCLUDED.provider_metadata_json,
                    updated_at = CURRENT_TIMESTAMP
                {conflict_where}
            """
        with self._require_connection().cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO workout_weather (
                    workout_id,
                    provider,
                    weather_timestamp,
                    weather_ts,
                    latitude,
                    longitude,
                    temperature,
                    temperature_unit,
                    apparent_temperature,
                    apparent_temperature_unit,
                    humidity,
                    humidity_unit,
                    wind_speed,
                    wind_speed_unit,
                    wind_direction,
                    wind_direction_unit,
                    wind_gusts,
                    wind_gusts_unit,
                    precipitation,
                    precipitation_unit,
                    weather_code,
                    workout_summary_json,
                    provider_metadata_json
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb
                )
                {conflict_clause}
                """,
                (
                    workout_id,
                    observation.provider,
                    observation.weather_timestamp,
                    observation.weather_ts,
                    latitude,
                    longitude,
                    observation.temperature,
                    observation.temperature_unit,
                    observation.apparent_temperature,
                    observation.apparent_temperature_unit,
                    observation.humidity,
                    observation.humidity_unit,
                    observation.wind_speed,
                    observation.wind_speed_unit,
                    observation.wind_direction,
                    observation.wind_direction_unit,
                    observation.wind_gusts,
                    observation.wind_gusts_unit,
                    observation.precipitation,
                    observation.precipitation_unit,
                    observation.weather_code,
                    json.dumps(observation.workout_summary, sort_keys=True),
                    json.dumps(observation.provider_metadata, sort_keys=True),
                ),
            )
            return cursor.rowcount == 1

    def try_acquire_weather_enrichment_lock(self, provider: str) -> bool:
        """Acquire a session lock shared by timer and event-driven enrichment."""

        connection = self._require_connection()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT pg_try_advisory_lock(
                    hashtextextended(%s, 0)
                ) AS acquired
                """,
                (f"health-data-hub-weather:{provider}",),
            )
            row = cursor.fetchone()
        connection.commit()
        return bool(row and row["acquired"])

    def release_weather_enrichment_lock(self, provider: str) -> None:
        """Release the session lock used to serialize provider requests."""

        connection = self._require_connection()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT pg_advisory_unlock(
                    hashtextextended(%s, 0)
                )
                """,
                (f"health-data-hub-weather:{provider}",),
            )
        connection.commit()

    def complete_import(
        self,
        import_id: int | str,
        export_date: str | None,
        counts: dict[str, int],
        *,
        completed_at: str | None = None,
        stored_path: str | None = None,
    ) -> None:
        with self._require_connection().cursor() as cursor:
            cursor.execute(
                """
                UPDATE imports
                SET export_date = %s,
                    status = %s,
                    counts_json = %s::jsonb,
                    completed_at = COALESCE(%s, CURRENT_TIMESTAMP),
                    stored_path = COALESCE(%s, stored_path),
                    error_text = NULL
                WHERE id = %s
                """,
                (
                    export_date,
                    "complete",
                    json.dumps(counts, sort_keys=True),
                    completed_at,
                    stored_path,
                    import_id,
                ),
            )

    def fail_import(
        self,
        import_id: int | str,
        error_text: str,
        *,
        completed_at: str | None = None,
        stored_path: str | None = None,
    ) -> None:
        connection = self._require_connection()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE imports
                SET status = %s,
                    error_text = %s,
                    completed_at = COALESCE(%s, CURRENT_TIMESTAMP),
                    stored_path = COALESCE(%s, stored_path)
                WHERE id = %s
                """,
                ("failed", error_text, completed_at, stored_path, import_id),
            )
        connection.commit()

    def commit(self) -> None:
        self._require_connection().commit()

    def rollback(self) -> None:
        self._require_connection().rollback()

    def close(self) -> None:
        if self.connection is None:
            return
        self.connection.close()
        self.connection = None
        self._cache = None

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Self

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
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.type_ids: dict[str, int] = {}
        self.source_ids: dict[tuple[str, str], int] = {}
        self.device_ids: dict[str, int] = {}

    def get_type_id(self, identifier: str) -> int:
        cached = self.type_ids.get(identifier)
        if cached is not None:
            return cached
        self.connection.execute(
            "INSERT OR IGNORE INTO record_types (identifier, short_name, kind) VALUES (?, ?, ?)",
            (identifier, short_identifier(identifier), record_kind(identifier)),
        )
        row = self.connection.execute(
            "SELECT id FROM record_types WHERE identifier = ?",
            (identifier,),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"Unable to resolve record type: {identifier}")
        self.type_ids[identifier] = row[0]
        return row[0]

    def get_source_id(self, name: str | None, version: str | None) -> int | None:
        if not name:
            return None
        key = (name, version or "")
        cached = self.source_ids.get(key)
        if cached is not None:
            return cached
        self.connection.execute(
            "INSERT OR IGNORE INTO sources (name, version) VALUES (?, ?)",
            key,
        )
        row = self.connection.execute(
            "SELECT id FROM sources WHERE name = ? AND version = ?",
            key,
        ).fetchone()
        if row is None:
            raise RuntimeError(f"Unable to resolve source: {key}")
        self.source_ids[key] = row[0]
        return row[0]

    def get_device_id(self, raw_device: str | None) -> int | None:
        if not raw_device:
            return None
        cached = self.device_ids.get(raw_device)
        if cached is not None:
            return cached
        fields = parse_device(raw_device)
        self.connection.execute(
            """
            INSERT OR IGNORE INTO devices (
                raw_device,
                name,
                manufacturer,
                model,
                hardware,
                software,
                local_identifier,
                udi_device_identifier
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
        row = self.connection.execute(
            "SELECT id FROM devices WHERE raw_device = ?",
            (raw_device,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Unable to resolve device")
        self.device_ids[raw_device] = row[0]
        return row[0]


class SQLiteHealthDataStore:
    """SQLite implementation of the Apple Health storage contract."""

    def __init__(
        self,
        database_path: Path,
        *,
        append: bool = False,
        overwrite: bool = False,
    ) -> None:
        self.database_path = database_path
        self.append = append
        self.overwrite = overwrite
        self.connection: sqlite3.Connection | None = None
        self._cache: _LookupCache | None = None
        self._wal_enabled = False

    def __enter__(self) -> Self:
        self.initialize()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def initialize(self) -> None:
        if self.connection is not None:
            return
        if self.database_path.exists():
            if self.overwrite:
                self._remove_existing_database_files()
            elif not self.append:
                raise FileExistsError(
                    f"{self.database_path} already exists. Use append mode, overwrite mode, or a different path."
                )
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.database_path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(self._schema_sql())
        self._migrate_ingestion_columns()
        weather_columns = {
            row[1] for row in self.connection.execute("PRAGMA table_info(workout_weather)")
        }
        if "workout_summary_json" not in weather_columns:
            self.connection.execute(
                "ALTER TABLE workout_weather ADD COLUMN workout_summary_json TEXT NOT NULL DEFAULT '{}'"
            )
        self._migrate_activity_summary_identity()
        self.connection.commit()
        self._cache = _LookupCache(self.connection)
        journal_mode = self.connection.execute("PRAGMA journal_mode").fetchone()[0]
        self._wal_enabled = str(journal_mode).upper() == "WAL"

    def _schema_sql(self) -> str:
        return resources.files("health_data_hub.database.schema").joinpath(
            "sqlite.sql"
        ).read_text(encoding="utf-8")

    def _migrate_ingestion_columns(self) -> None:
        connection = self._require_connection()
        existing = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(imports)")
        }
        columns = {
            "filename": "TEXT",
            "file_sha256": "TEXT",
            "parser_version": "TEXT",
            "completed_at": "TEXT",
            "stored_path": "TEXT",
        }
        for name, sql_type in columns.items():
            if name not in existing:
                connection.execute(f"ALTER TABLE imports ADD COLUMN {name} {sql_type}")
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_imports_successful_file_sha256
            ON imports(file_sha256)
            WHERE file_sha256 IS NOT NULL
              AND status IN ('complete', 'completed', 'SUCCESS')
            """
        )

    def _migrate_activity_summary_identity(self) -> None:
        connection = self._require_connection()
        missing_dates = connection.execute(
            "SELECT COUNT(*) FROM activity_summaries WHERE date_components IS NULL"
        ).fetchone()[0]
        if missing_dates:
            raise RuntimeError(
                "Cannot migrate activity summaries: "
                f"{missing_dates} row(s) have no date_components"
            )

        connection.execute(
            """
            WITH ranked AS (
                SELECT activity_summaries.id,
                       ROW_NUMBER() OVER (
                           PARTITION BY activity_summaries.date_components
                           ORDER BY
                               CASE
                                   WHEN LOWER(COALESCE(imports.status, ''))
                                        IN ('complete', 'completed', 'success')
                                   THEN 0
                                   ELSE 1
                               END,
                               imports.imported_at DESC,
                               activity_summaries.import_id DESC,
                               activity_summaries.id DESC
                       ) AS row_number
                FROM activity_summaries
                LEFT JOIN imports ON imports.id = activity_summaries.import_id
            )
            DELETE FROM activity_summaries
            WHERE id IN (
                SELECT id FROM ranked WHERE row_number > 1
            )
            """
        )
        connection.execute("DROP INDEX IF EXISTS idx_activity_summaries_date")
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_activity_summaries_date
            ON activity_summaries(date_components)
            """
        )

    def _require_connection(self) -> sqlite3.Connection:
        if self.connection is None:
            raise RuntimeError("Store is not initialized")
        return self.connection

    def _require_cache(self) -> _LookupCache:
        if self._cache is None:
            raise RuntimeError("Store is not initialized")
        return self._cache

    def _remove_existing_database_files(self) -> None:
        for path in (
            self.database_path,
            Path(f"{self.database_path}-wal"),
            Path(f"{self.database_path}-shm"),
        ):
            if path.exists():
                path.unlink()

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
        connection = self._require_connection()
        cursor = connection.execute(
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
            VALUES (?, ?, ?, ?, ?, ?, ?)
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
        if cursor.lastrowid is None:
            raise RuntimeError("Unable to create import record")
        return int(cursor.lastrowid)

    def find_completed_import(self, file_sha256: str) -> CompletedImport | None:
        row = self._require_connection().execute(
            """
            SELECT id, imported_at, completed_at, file_sha256
            FROM imports
            WHERE file_sha256 = ?
              AND status IN ('complete', 'completed', 'SUCCESS')
            ORDER BY completed_at DESC, id DESC
            LIMIT 1
            """,
            (file_sha256,),
        ).fetchone()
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
        connection = self._require_connection()
        rows = [(import_id, key, value) for key, value in metadata.entries.items()]
        if not rows:
            return 0
        connection.executemany(
            """
            INSERT OR REPLACE INTO export_metadata (import_id, key, value)
            VALUES (?, ?, ?)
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
        before = connection.total_changes
        connection.executemany(
            """
            INSERT OR IGNORE INTO records (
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
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            record_rows,
        )
        inserted_records = connection.total_changes - before
        if metadata_rows:
            connection.executemany(
                """
                INSERT OR IGNORE INTO record_metadata (
                    record_hash,
                    key,
                    value,
                    value_numeric
                ) VALUES (?, ?, ?, ?)
                """,
                metadata_rows,
            )
        return inserted_records

    def write_correlation(
        self,
        import_id: int | str,
        correlation: Correlation,
    ) -> int:
        connection = self._require_connection()
        before = connection.total_changes
        connection.execute(
            """
            INSERT OR IGNORE INTO correlations (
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
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        inserted_correlations = connection.total_changes - before
        row = connection.execute(
            "SELECT id FROM correlations WHERE correlation_hash = ?",
            (correlation.correlation_hash,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Unable to resolve correlation")
        correlation_id = int(row[0])
        record_rows, metadata_rows = self._record_rows(
            import_id,
            correlation.records,
            correlation_id=correlation_id,
        )
        if record_rows:
            connection.executemany(
                """
                INSERT OR IGNORE INTO records (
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                record_rows,
            )
        if metadata_rows:
            connection.executemany(
                """
                INSERT OR IGNORE INTO record_metadata (
                    record_hash,
                    key,
                    value,
                    value_numeric
                ) VALUES (?, ?, ?, ?)
                """,
                metadata_rows,
            )
        return inserted_correlations

    def write_workout(self, import_id: int | str, workout: Workout) -> int:
        connection = self._require_connection()
        before = connection.total_changes
        connection.execute(
            """
            INSERT OR IGNORE INTO workouts (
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
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                json_or_none({item.key: item.value for item in workout.metadata}),
                json_or_none(workout.extra_attributes),
            ),
        )
        inserted_workouts = connection.total_changes - before
        row = connection.execute(
            "SELECT id FROM workouts WHERE workout_hash = ?",
            (workout.workout_hash,),
        ).fetchone()
        if row is None:
            raise RuntimeError("Unable to resolve workout")
        workout_id = int(row[0])

        if workout.statistics:
            connection.executemany(
                """
                INSERT OR IGNORE INTO workout_statistics (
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            connection.executemany(
                """
                INSERT OR IGNORE INTO workout_events (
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            connection.executemany(
                """
                INSERT OR IGNORE INTO workout_routes (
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            connection.executemany(
                """
                INSERT OR IGNORE INTO workout_activities (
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
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        return inserted_workouts

    def write_activity_summary(
        self,
        import_id: int | str,
        summary: ActivitySummary,
    ) -> int:
        connection = self._require_connection()
        before = connection.total_changes
        connection.execute(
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
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (date_components) DO UPDATE SET
                summary_hash = excluded.summary_hash,
                import_id = excluded.import_id,
                active_energy_burned = excluded.active_energy_burned,
                active_energy_burned_goal = excluded.active_energy_burned_goal,
                active_energy_burned_unit = excluded.active_energy_burned_unit,
                apple_exercise_time = excluded.apple_exercise_time,
                apple_exercise_time_goal = excluded.apple_exercise_time_goal,
                apple_stand_hours = excluded.apple_stand_hours,
                apple_stand_hours_goal = excluded.apple_stand_hours_goal,
                extras_json = excluded.extras_json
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
        return connection.total_changes - before

    def write_clinical_record(
        self,
        import_id: int | str,
        record: ClinicalRecord,
    ) -> int:
        connection = self._require_connection()
        before = connection.total_changes
        connection.execute(
            """
            INSERT OR IGNORE INTO clinical_records (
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
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        return connection.total_changes - before

    def write_unhandled_element(
        self,
        import_id: int | str,
        element: UnhandledElement,
    ) -> int:
        connection = self._require_connection()
        before = connection.total_changes
        connection.execute(
            """
            INSERT OR IGNORE INTO unhandled_elements (
                element_hash,
                import_id,
                tag,
                attributes_json,
                child_tags_json
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                element.element_hash,
                import_id,
                element.tag,
                json_or_none(element.attributes),
                json_or_none(element.child_tags),
            ),
        )
        return connection.total_changes - before

    def write_route_points(
        self,
        route_hash: str,
        points: Sequence[RoutePoint],
    ) -> int:
        if not points:
            return 0
        connection = self._require_connection()
        row = connection.execute(
            "SELECT id FROM workout_routes WHERE route_hash = ?",
            (route_hash,),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"Unable to resolve workout route: {route_hash}")
        workout_route_id = int(row[0])
        before = connection.total_changes
        connection.executemany(
            """
            INSERT OR IGNORE INTO route_points (
                workout_route_id,
                sequence,
                latitude,
                longitude,
                elevation,
                recorded_at,
                recorded_ts,
                extensions_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
        return connection.total_changes - before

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
                          AND existing_weather.provider = ?
                    )
                    OR EXISTS (
                        SELECT 1
                        FROM workout_weather AS provisional_weather
                        WHERE provisional_weather.workout_id = w.id
                          AND provisional_weather.provider = ?
                          AND json_extract(
                              provisional_weather.provider_metadata_json,
                              '$.provisional'
                          ) = 1
                          AND CAST(
                              json_extract(
                                  provisional_weather.provider_metadata_json,
                                  '$.refresh_after_ts'
                              ) AS INTEGER
                          ) <= CAST(strftime('%s', 'now') AS INTEGER)
                    )
                )
                """
            )
            parameters.extend((provider, provider))
        if workout_ids is not None:
            placeholders = ", ".join("?" for _ in workout_ids)
            conditions.append(f"w.id IN ({placeholders})")
            parameters.extend(workout_ids)
        if start_date is not None:
            conditions.append("w.local_date >= ?")
            parameters.append(start_date.isoformat())
        if end_date is not None:
            conditions.append("w.local_date <= ?")
            parameters.append(end_date.isoformat())
        if import_id is not None:
            conditions.append("w.import_id = ?")
            parameters.append(import_id)
        if limit is not None and workout_ids is None:
            # Do not fill a bounded timer batch with rows that cannot make a
            # provider request. No skip state is persisted, so adding a valid
            # timestamp or route point makes the workout eligible later.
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
                LIMIT ?
            """
            parameters.append(limit)

        rows = self._require_connection().execute(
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
        ).fetchall()
        return [
            WeatherEnrichmentCandidate(
                workout_id=int(row["workout_id"]),
                end_ts=int(row["end_ts"]) if row["end_ts"] is not None else None,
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
            WHERE json_extract(
                      workout_weather.provider_metadata_json,
                      '$.provisional'
                  ) = 1
              AND COALESCE(
                      json_extract(excluded.provider_metadata_json, '$.provisional'),
                      0
                  ) = 0
        """
        if force:
            conflict_where = ""
        conflict_clause = f"""
                ON CONFLICT (workout_id, provider) DO UPDATE SET
                    weather_timestamp = excluded.weather_timestamp,
                    weather_ts = excluded.weather_ts,
                    latitude = excluded.latitude,
                    longitude = excluded.longitude,
                    temperature = excluded.temperature,
                    temperature_unit = excluded.temperature_unit,
                    apparent_temperature = excluded.apparent_temperature,
                    apparent_temperature_unit = excluded.apparent_temperature_unit,
                    humidity = excluded.humidity,
                    humidity_unit = excluded.humidity_unit,
                    wind_speed = excluded.wind_speed,
                    wind_speed_unit = excluded.wind_speed_unit,
                    wind_direction = excluded.wind_direction,
                    wind_direction_unit = excluded.wind_direction_unit,
                    wind_gusts = excluded.wind_gusts,
                    wind_gusts_unit = excluded.wind_gusts_unit,
                    precipitation = excluded.precipitation,
                    precipitation_unit = excluded.precipitation_unit,
                    weather_code = excluded.weather_code,
                    workout_summary_json = {summary_update_sql("sqlite")},
                    provider_metadata_json = excluded.provider_metadata_json,
                    updated_at = CURRENT_TIMESTAMP
                {conflict_where}
            """
        cursor = self._require_connection().execute(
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
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        """SQLite deployments are single-process and need no external lock."""

        del provider
        return True

    def release_weather_enrichment_lock(self, provider: str) -> None:
        del provider

    def complete_import(
        self,
        import_id: int | str,
        export_date: str | None,
        counts: dict[str, int],
        *,
        completed_at: str | None = None,
        stored_path: str | None = None,
    ) -> None:
        connection = self._require_connection()
        connection.execute(
            """
            UPDATE imports
            SET export_date = ?,
                status = ?,
                counts_json = ?,
                completed_at = COALESCE(?, CURRENT_TIMESTAMP),
                stored_path = COALESCE(?, stored_path),
                error_text = NULL
            WHERE id = ?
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
        connection.execute("ANALYZE")

    def fail_import(
        self,
        import_id: int | str,
        error_text: str,
        *,
        completed_at: str | None = None,
        stored_path: str | None = None,
    ) -> None:
        connection = self._require_connection()
        connection.execute(
            """
            UPDATE imports
            SET status = ?,
                error_text = ?,
                completed_at = COALESCE(?, CURRENT_TIMESTAMP),
                stored_path = COALESCE(?, stored_path)
            WHERE id = ?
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
        try:
            if self._wal_enabled:
                self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            self.connection.close()
            self.connection = None
            self._cache = None

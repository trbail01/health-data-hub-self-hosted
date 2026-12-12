from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from health_data_hub.database.base import HealthDataStore
from health_data_hub.models.apple_health import (
    ActivitySummary,
    ClinicalRecord,
    Correlation,
    ExportMetadata,
    HealthRecord,
    ImportDetails,
    UnhandledElement,
    Workout,
)
from health_data_hub.parsers.apple_health_gpx import iter_gpx_points
from health_data_hub.parsers.apple_health_xml import iter_apple_health_items


@dataclass(slots=True, frozen=True)
class ImportOutcome:
    """Counters and export metadata produced by the streaming importer."""

    counts: dict[str, int]
    export_date: str | None


class AppleHealthImporter:
    """Coordinate streaming Apple Health parsing and persistence."""

    def __init__(
        self,
        store: HealthDataStore,
        *,
        batch_size: int = 5_000,
        commit_interval: int = 50_000,
        parse_routes: bool = False,
    ) -> None:
        self.store = store
        self.batch_size = batch_size
        self.commit_interval = commit_interval
        self.parse_routes = parse_routes

    def run(self, xml_path: Path) -> dict[str, int]:
        """Import a single Apple Health export file."""

        import_id: int | str | None = None
        self.store.initialize()

        try:
            details = ImportDetails(
                source_path=str(xml_path.resolve()),
                source_size=xml_path.stat().st_size if xml_path.exists() else None,
                imported_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            import_id = self.store.begin_import(details)
            self.store.commit()
            outcome = self.process_started_import(xml_path, import_id)
            self.store.complete_import(import_id, outcome.export_date, outcome.counts)
            self.store.commit()
            return outcome.counts
        except Exception as error:
            self.store.rollback()
            if import_id is not None:
                self.store.fail_import(import_id, str(error))
            raise
        finally:
            self.store.close()

    def process_started_import(
        self,
        xml_path: Path,
        import_id: int | str,
    ) -> ImportOutcome:
        """Stream XML into an import row that has already been created.

        The caller owns store connection setup, final status updates, rollback,
        and store closure. Periodic commits intentionally remain part of the
        streaming import so very large exports do not require one transaction.
        """

        counts: Counter[str] = Counter()
        export_date: str | None = None
        top_level_processed = 0
        record_batch: list[HealthRecord] = []
        activity_summaries: list[ActivitySummary] = []

        def flush_records() -> None:
            nonlocal record_batch
            if record_batch:
                counts["records_persisted"] += self.store.write_records(
                    import_id,
                    record_batch,
                )
                record_batch = []

        for item in iter_apple_health_items(xml_path):
            if isinstance(item, ExportMetadata):
                self.store.write_export_metadata(import_id, item)
                counts["export_metadata_items"] += 1
                if item.source_tag == "ExportDate":
                    export_date = item.entries.get("export_date") or export_date
            elif isinstance(item, HealthRecord):
                record_batch.append(item)
                counts["records_seen"] += 1
            elif isinstance(item, Correlation):
                flush_records()
                counts["correlations_seen"] += 1
                counts["correlation_records_seen"] += len(item.records)
                counts["correlations_persisted"] += self.store.write_correlation(
                    import_id,
                    item,
                )
            elif isinstance(item, Workout):
                flush_records()
                counts["workouts_seen"] += 1
                counts["workouts_persisted"] += self.store.write_workout(
                    import_id,
                    item,
                )
                counts["workout_statistics_seen"] += len(item.statistics)
                counts["workout_events_seen"] += len(item.events)
                counts["workout_activities_seen"] += len(item.activities)
                counts["workout_routes_seen"] += len(item.routes)
                if self.parse_routes:
                    for route in item.routes:
                        if not route.file_path:
                            continue
                        route_path = xml_path.parent / route.file_path.lstrip("/\\")
                        if not route_path.is_file():
                            counts["route_files_missing"] += 1
                            continue
                        route_batch = []
                        for point in iter_gpx_points(route_path):
                            route_batch.append(point)
                            if len(route_batch) >= self.batch_size:
                                counts[
                                    "route_points_persisted"
                                ] += self.store.write_route_points(
                                    route.route_hash,
                                    route_batch,
                                )
                                route_batch = []
                        if route_batch:
                            counts[
                                "route_points_persisted"
                            ] += self.store.write_route_points(
                                route.route_hash,
                                route_batch,
                            )
                        counts["route_files_parsed"] += 1
            elif isinstance(item, ActivitySummary):
                flush_records()
                counts["activity_summaries_seen"] += 1
                activity_summaries.append(item)
            elif isinstance(item, ClinicalRecord):
                flush_records()
                counts["clinical_records_seen"] += 1
                counts[
                    "clinical_records_persisted"
                ] += self.store.write_clinical_record(import_id, item)
            elif isinstance(item, UnhandledElement):
                flush_records()
                counts[f"unhandled_{item.tag}"] += 1
                counts["unhandled_persisted"] += self.store.write_unhandled_element(
                    import_id,
                    item,
                )

            top_level_processed += 1
            if len(record_batch) >= self.batch_size:
                flush_records()
            if top_level_processed and top_level_processed % self.commit_interval == 0:
                flush_records()
                self.store.commit()

        flush_records()
        for summary in activity_summaries:
            counts[
                "activity_summaries_persisted"
            ] += self.store.write_activity_summary(import_id, summary)
        return ImportOutcome(counts=dict(counts), export_date=export_date)

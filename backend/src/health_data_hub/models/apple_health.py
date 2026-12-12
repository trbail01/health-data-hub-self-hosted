from __future__ import annotations

from dataclasses import dataclass, field
from typing import TypeAlias


@dataclass(slots=True)
class ImportDetails:
    """Details about a single import attempt."""

    source_path: str
    source_size: int | None
    imported_at: str
    status: str = "running"
    filename: str | None = None
    file_sha256: str | None = None
    parser_version: str | None = None


@dataclass(slots=True, frozen=True)
class CompletedImport:
    """A completed archive import matched by its SHA-256 digest."""

    import_id: int | str
    imported_at: str
    completed_at: str | None
    file_sha256: str


@dataclass(slots=True)
class ExportMetadata:
    """Export-level metadata emitted by the XML parser."""

    source_tag: str
    entries: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class RecordMetadata:
    """Metadata associated with a health record or workout child object."""

    key: str
    value: str
    value_numeric: float | None = None
    unit: str | None = None


@dataclass(slots=True)
class HealthRecord:
    """A normalized Apple Health record."""

    record_hash: str
    type_identifier: str
    type_short: str | None
    record_kind: str
    source_name: str | None
    source_version: str | None
    device: str | None
    unit: str | None
    creation_date: str | None
    start_date: str | None
    end_date: str | None
    creation_ts: int | None
    start_ts: int | None
    end_ts: int | None
    local_date: str | None
    timezone_offset_minutes: int | None
    value: str | None
    value_numeric: float | None
    value_short: str | None
    metadata: list[RecordMetadata] = field(default_factory=list)
    extra_attributes: dict[str, str] = field(default_factory=dict)
    parent_correlation_hash: str | None = None


@dataclass(slots=True)
class Correlation:
    """A correlation container with child health records."""

    correlation_hash: str
    type_identifier: str | None
    type_short: str | None
    source_name: str | None
    source_version: str | None
    device: str | None
    creation_date: str | None
    start_date: str | None
    end_date: str | None
    creation_ts: int | None
    start_ts: int | None
    end_ts: int | None
    local_date: str | None
    timezone_offset_minutes: int | None
    metadata: list[RecordMetadata] = field(default_factory=list)
    extra_attributes: dict[str, str] = field(default_factory=dict)
    records: list[HealthRecord] = field(default_factory=list)


@dataclass(slots=True)
class WorkoutStatistic:
    """A statistic attached to a workout."""

    statistic_hash: str
    workout_hash: str
    type_identifier: str | None
    type_short: str | None
    start_date: str | None
    end_date: str | None
    start_ts: int | None
    end_ts: int | None
    average: float | None
    minimum: float | None
    maximum: float | None
    sum: float | None
    most_recent: float | None
    unit: str | None
    extra_attributes: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class WorkoutEvent:
    """An event attached to a workout."""

    event_hash: str
    workout_hash: str
    type_identifier: str | None
    type_short: str | None
    event_date: str | None
    event_ts: int | None
    duration: float | None
    duration_unit: str | None
    metadata: list[RecordMetadata] = field(default_factory=list)
    extra_attributes: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class WorkoutActivity:
    """A child activity attached to a workout."""

    activity_hash: str
    workout_hash: str
    activity_type: str | None
    activity_type_short: str | None
    start_date: str | None
    end_date: str | None
    start_ts: int | None
    end_ts: int | None
    duration: float | None
    duration_unit: str | None
    total_distance: float | None
    total_distance_unit: str | None
    total_energy_burned: float | None
    total_energy_burned_unit: str | None
    metadata: list[RecordMetadata] = field(default_factory=list)
    extra_attributes: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class WorkoutRoute:
    """A workout route reference that may point to a GPX file."""

    route_hash: str
    workout_hash: str
    source_name: str | None
    source_version: str | None
    creation_date: str | None
    start_date: str | None
    end_date: str | None
    creation_ts: int | None
    start_ts: int | None
    end_ts: int | None
    file_path: str | None
    metadata: list[RecordMetadata] = field(default_factory=list)
    extra_attributes: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class Workout:
    """A normalized Apple Health workout."""

    workout_hash: str
    activity_type: str | None
    activity_type_short: str | None
    source_name: str | None
    source_version: str | None
    device: str | None
    creation_date: str | None
    start_date: str | None
    end_date: str | None
    creation_ts: int | None
    start_ts: int | None
    end_ts: int | None
    local_date: str | None
    timezone_offset_minutes: int | None
    duration: float | None
    duration_unit: str | None
    total_distance: float | None
    total_distance_unit: str | None
    total_energy_burned: float | None
    total_energy_burned_unit: str | None
    metadata: list[RecordMetadata] = field(default_factory=list)
    extra_attributes: dict[str, str] = field(default_factory=dict)
    statistics: list[WorkoutStatistic] = field(default_factory=list)
    events: list[WorkoutEvent] = field(default_factory=list)
    activities: list[WorkoutActivity] = field(default_factory=list)
    routes: list[WorkoutRoute] = field(default_factory=list)


@dataclass(slots=True)
class RoutePoint:
    """A single streamed GPX route point."""

    sequence: int
    latitude: float
    longitude: float
    elevation: float | None
    recorded_at: str | None
    recorded_ts: int | None
    extensions: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class ActivitySummary:
    """A daily Apple activity summary."""

    summary_hash: str
    date_components: str
    active_energy_burned: float | None
    active_energy_burned_goal: float | None
    active_energy_burned_unit: str | None
    apple_exercise_time: float | None
    apple_exercise_time_goal: float | None
    apple_stand_hours: float | None
    apple_stand_hours_goal: float | None
    extra_attributes: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class ClinicalRecord:
    """A clinical record reference from Apple Health."""

    clinical_hash: str
    type_identifier: str | None
    type_short: str | None
    identifier: str | None
    source_name: str | None
    source_url: str | None
    fhir_version: str | None
    received_date: str | None
    received_ts: int | None
    resource_file_path: str | None
    attributes: dict[str, str] = field(default_factory=dict)
    extra_attributes: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class UnhandledElement:
    """A summary of an unfamiliar top-level XML element."""

    element_hash: str
    tag: str
    attributes: dict[str, str] = field(default_factory=dict)
    child_tags: dict[str, int] = field(default_factory=dict)


ParsedAppleHealthItem: TypeAlias = (
    ExportMetadata
    | HealthRecord
    | Correlation
    | Workout
    | ActivitySummary
    | ClinicalRecord
    | UnhandledElement
)


__all__ = [
    "ActivitySummary",
    "ClinicalRecord",
    "Correlation",
    "ExportMetadata",
    "HealthRecord",
    "ImportDetails",
    "ParsedAppleHealthItem",
    "RecordMetadata",
    "RoutePoint",
    "UnhandledElement",
    "Workout",
    "WorkoutActivity",
    "WorkoutEvent",
    "WorkoutRoute",
    "WorkoutStatistic",
]

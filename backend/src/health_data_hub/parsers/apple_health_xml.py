from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from datetime import date
from pathlib import Path

from health_data_hub.models.apple_health import (
    ActivitySummary,
    ClinicalRecord,
    Correlation,
    ExportMetadata,
    HealthRecord,
    ParsedAppleHealthItem,
    RecordMetadata,
    UnhandledElement,
    Workout,
    WorkoutActivity,
    WorkoutEvent,
    WorkoutRoute,
    WorkoutStatistic,
)
from health_data_hub.parsers.apple_health_helpers import (
    child_metadata,
    child_tag_counts,
    extras,
    local_name,
    normalize_device,
    parse_apple_date,
    parse_number_and_unit,
    record_kind,
    short_identifier,
    stable_hash,
    to_number,
)

_RECORD_KNOWN = {
    "type",
    "sourceName",
    "sourceVersion",
    "device",
    "unit",
    "creationDate",
    "startDate",
    "endDate",
    "value",
}
_CORRELATION_KNOWN = {
    "type",
    "sourceName",
    "sourceVersion",
    "device",
    "creationDate",
    "startDate",
    "endDate",
}
_WORKOUT_KNOWN = {
    "workoutActivityType",
    "sourceName",
    "sourceVersion",
    "device",
    "creationDate",
    "startDate",
    "endDate",
    "duration",
    "durationUnit",
    "totalDistance",
    "totalDistanceUnit",
    "totalEnergyBurned",
    "totalEnergyBurnedUnit",
}
_WORKOUT_STAT_KNOWN = {
    "type",
    "startDate",
    "endDate",
    "average",
    "minimum",
    "maximum",
    "sum",
    "mostRecent",
    "unit",
}
_WORKOUT_EVENT_KNOWN = {"type", "date", "duration", "durationUnit"}
_WORKOUT_ROUTE_KNOWN = {"sourceName", "sourceVersion", "creationDate", "startDate", "endDate"}
_WORKOUT_ACTIVITY_KNOWN = {
    "workoutActivityType",
    "startDate",
    "endDate",
    "duration",
    "durationUnit",
    "totalDistance",
    "totalDistanceUnit",
    "totalEnergyBurned",
    "totalEnergyBurnedUnit",
}
_ACTIVITY_SUMMARY_KNOWN = {
    "dateComponents",
    "activeEnergyBurned",
    "activeEnergyBurnedGoal",
    "activeEnergyBurnedUnit",
    "appleExerciseTime",
    "appleExerciseTimeGoal",
    "appleStandHours",
    "appleStandHoursGoal",
}
_CLINICAL_KNOWN = {
    "type",
    "identifier",
    "sourceName",
    "sourceURL",
    "fhirVersion",
    "receivedDate",
    "resourceFilePath",
}


def _metadata_models(element: ET.Element) -> list[RecordMetadata]:
    result: list[RecordMetadata] = []
    for key, value in child_metadata(element).items():
        parsed = parse_number_and_unit(value)
        result.append(
            RecordMetadata(
                key=key,
                value=value,
                value_numeric=parsed.value,
                unit=parsed.unit,
            )
        )
    return result


def _metadata_mapping(metadata: list[RecordMetadata]) -> dict[str, str]:
    return {item.key: item.value for item in metadata}


def _hash_attributes(attributes: dict[str, str]) -> dict[str, str | None]:
    """Return attributes with export-unstable device pointers removed."""

    normalized: dict[str, str | None] = dict(attributes)
    if "device" in normalized:
        normalized["device"] = normalize_device(normalized["device"])
    return normalized


def _build_record(
    attributes: dict[str, str],
    metadata: list[RecordMetadata],
    *,
    parent_correlation_hash: str | None = None,
) -> HealthRecord:
    identifier = attributes.get("type", "UnknownRecordType")
    value = attributes.get("value")
    value_numeric = to_number(value)
    value_short = short_identifier(value) if value_numeric is None else None
    creation = parse_apple_date(attributes.get("creationDate"))
    start = parse_apple_date(attributes.get("startDate"))
    end = parse_apple_date(attributes.get("endDate"))
    extra_attributes = extras(attributes, _RECORD_KNOWN)
    device = normalize_device(attributes.get("device"))
    record_hash = stable_hash(
        identifier,
        attributes.get("sourceName"),
        attributes.get("sourceVersion"),
        device,
        attributes.get("unit"),
        attributes.get("creationDate"),
        attributes.get("startDate"),
        attributes.get("endDate"),
        value,
        _metadata_mapping(metadata),
        extra_attributes,
        parent_correlation_hash,
    )
    return HealthRecord(
        record_hash=record_hash,
        type_identifier=identifier,
        type_short=short_identifier(identifier),
        record_kind=record_kind(identifier),
        source_name=attributes.get("sourceName"),
        source_version=attributes.get("sourceVersion"),
        device=device,
        unit=attributes.get("unit"),
        creation_date=attributes.get("creationDate"),
        start_date=attributes.get("startDate"),
        end_date=attributes.get("endDate"),
        creation_ts=creation.timestamp,
        start_ts=start.timestamp,
        end_ts=end.timestamp,
        local_date=start.local_date,
        timezone_offset_minutes=start.timezone_offset_minutes,
        value=value,
        value_numeric=value_numeric,
        value_short=value_short,
        metadata=metadata,
        extra_attributes=extra_attributes,
        parent_correlation_hash=parent_correlation_hash,
    )


def _build_correlation(element: ET.Element) -> Correlation:
    attributes = dict(element.attrib)
    metadata = _metadata_models(element)
    extra_attributes = extras(attributes, _CORRELATION_KNOWN)
    correlation_hash = stable_hash(
        _hash_attributes(attributes),
        _metadata_mapping(metadata),
        extra_attributes,
    )
    creation = parse_apple_date(attributes.get("creationDate"))
    start = parse_apple_date(attributes.get("startDate"))
    end = parse_apple_date(attributes.get("endDate"))
    records: list[HealthRecord] = []
    for child in element:
        if local_name(child.tag) != "Record":
            continue
        records.append(
            _build_record(
                dict(child.attrib),
                _metadata_models(child),
                parent_correlation_hash=correlation_hash,
            )
        )
    return Correlation(
        correlation_hash=correlation_hash,
        type_identifier=attributes.get("type"),
        type_short=short_identifier(attributes.get("type")),
        source_name=attributes.get("sourceName"),
        source_version=attributes.get("sourceVersion"),
        device=normalize_device(attributes.get("device")),
        creation_date=attributes.get("creationDate"),
        start_date=attributes.get("startDate"),
        end_date=attributes.get("endDate"),
        creation_ts=creation.timestamp,
        start_ts=start.timestamp,
        end_ts=end.timestamp,
        local_date=start.local_date,
        timezone_offset_minutes=start.timezone_offset_minutes,
        metadata=metadata,
        extra_attributes=extra_attributes,
        records=records,
    )


def _build_workout(element: ET.Element) -> Workout:
    attributes = dict(element.attrib)
    metadata = _metadata_models(element)
    extra_attributes = extras(attributes, _WORKOUT_KNOWN)
    workout_hash = stable_hash(
        _hash_attributes(attributes),
        _metadata_mapping(metadata),
        extra_attributes,
    )
    creation = parse_apple_date(attributes.get("creationDate"))
    start = parse_apple_date(attributes.get("startDate"))
    end = parse_apple_date(attributes.get("endDate"))
    workout = Workout(
        workout_hash=workout_hash,
        activity_type=attributes.get("workoutActivityType"),
        activity_type_short=short_identifier(attributes.get("workoutActivityType")),
        source_name=attributes.get("sourceName"),
        source_version=attributes.get("sourceVersion"),
        device=normalize_device(attributes.get("device")),
        creation_date=attributes.get("creationDate"),
        start_date=attributes.get("startDate"),
        end_date=attributes.get("endDate"),
        creation_ts=creation.timestamp,
        start_ts=start.timestamp,
        end_ts=end.timestamp,
        local_date=start.local_date,
        timezone_offset_minutes=start.timezone_offset_minutes,
        duration=to_number(attributes.get("duration")),
        duration_unit=attributes.get("durationUnit"),
        total_distance=to_number(attributes.get("totalDistance")),
        total_distance_unit=attributes.get("totalDistanceUnit"),
        total_energy_burned=to_number(attributes.get("totalEnergyBurned")),
        total_energy_burned_unit=attributes.get("totalEnergyBurnedUnit"),
        metadata=metadata,
        extra_attributes=extra_attributes,
    )

    for child in element:
        child_tag = local_name(child.tag)
        child_attributes = dict(child.attrib)
        if child_tag == "WorkoutStatistics":
            stat_extras = extras(child_attributes, _WORKOUT_STAT_KNOWN)
            stat_hash = stable_hash(
                workout_hash,
                _hash_attributes(child_attributes),
                stat_extras,
            )
            stat_start = parse_apple_date(child_attributes.get("startDate"))
            stat_end = parse_apple_date(child_attributes.get("endDate"))
            workout.statistics.append(
                WorkoutStatistic(
                    statistic_hash=stat_hash,
                    workout_hash=workout_hash,
                    type_identifier=child_attributes.get("type"),
                    type_short=short_identifier(child_attributes.get("type")),
                    start_date=child_attributes.get("startDate"),
                    end_date=child_attributes.get("endDate"),
                    start_ts=stat_start.timestamp,
                    end_ts=stat_end.timestamp,
                    average=to_number(child_attributes.get("average")),
                    minimum=to_number(child_attributes.get("minimum")),
                    maximum=to_number(child_attributes.get("maximum")),
                    sum=to_number(child_attributes.get("sum")),
                    most_recent=to_number(child_attributes.get("mostRecent")),
                    unit=child_attributes.get("unit"),
                    extra_attributes=stat_extras,
                )
            )
        elif child_tag == "WorkoutEvent":
            event_metadata = _metadata_models(child)
            event_extras = extras(child_attributes, _WORKOUT_EVENT_KNOWN)
            event_hash = stable_hash(
                workout_hash,
                _hash_attributes(child_attributes),
                _metadata_mapping(event_metadata),
                event_extras,
            )
            event_date = parse_apple_date(child_attributes.get("date"))
            workout.events.append(
                WorkoutEvent(
                    event_hash=event_hash,
                    workout_hash=workout_hash,
                    type_identifier=child_attributes.get("type"),
                    type_short=short_identifier(child_attributes.get("type")),
                    event_date=child_attributes.get("date"),
                    event_ts=event_date.timestamp,
                    duration=to_number(child_attributes.get("duration")),
                    duration_unit=child_attributes.get("durationUnit"),
                    metadata=event_metadata,
                    extra_attributes=event_extras,
                )
            )
        elif child_tag == "WorkoutRoute":
            route_metadata = _metadata_models(child)
            route_extras = extras(child_attributes, _WORKOUT_ROUTE_KNOWN)
            file_path = None
            for route_child in child:
                if local_name(route_child.tag) == "FileReference":
                    file_path = route_child.attrib.get("path")
                    break
            route_hash = stable_hash(
                workout_hash,
                _hash_attributes(child_attributes),
                file_path,
                _metadata_mapping(route_metadata),
                route_extras,
            )
            route_creation = parse_apple_date(child_attributes.get("creationDate"))
            route_start = parse_apple_date(child_attributes.get("startDate"))
            route_end = parse_apple_date(child_attributes.get("endDate"))
            workout.routes.append(
                WorkoutRoute(
                    route_hash=route_hash,
                    workout_hash=workout_hash,
                    source_name=child_attributes.get("sourceName"),
                    source_version=child_attributes.get("sourceVersion"),
                    creation_date=child_attributes.get("creationDate"),
                    start_date=child_attributes.get("startDate"),
                    end_date=child_attributes.get("endDate"),
                    creation_ts=route_creation.timestamp,
                    start_ts=route_start.timestamp,
                    end_ts=route_end.timestamp,
                    file_path=file_path,
                    metadata=route_metadata,
                    extra_attributes=route_extras,
                )
            )
        elif child_tag == "WorkoutActivity":
            activity_metadata = _metadata_models(child)
            activity_extras = extras(child_attributes, _WORKOUT_ACTIVITY_KNOWN)
            activity_hash = stable_hash(
                workout_hash,
                _hash_attributes(child_attributes),
                _metadata_mapping(activity_metadata),
                activity_extras,
            )
            activity_start = parse_apple_date(child_attributes.get("startDate"))
            activity_end = parse_apple_date(child_attributes.get("endDate"))
            workout.activities.append(
                WorkoutActivity(
                    activity_hash=activity_hash,
                    workout_hash=workout_hash,
                    activity_type=child_attributes.get("workoutActivityType"),
                    activity_type_short=short_identifier(child_attributes.get("workoutActivityType")),
                    start_date=child_attributes.get("startDate"),
                    end_date=child_attributes.get("endDate"),
                    start_ts=activity_start.timestamp,
                    end_ts=activity_end.timestamp,
                    duration=to_number(child_attributes.get("duration")),
                    duration_unit=child_attributes.get("durationUnit"),
                    total_distance=to_number(child_attributes.get("totalDistance")),
                    total_distance_unit=child_attributes.get("totalDistanceUnit"),
                    total_energy_burned=to_number(child_attributes.get("totalEnergyBurned")),
                    total_energy_burned_unit=child_attributes.get("totalEnergyBurnedUnit"),
                    metadata=activity_metadata,
                    extra_attributes=activity_extras,
                )
            )

    return workout


def _build_activity_summary(attributes: dict[str, str]) -> ActivitySummary:
    raw_date = attributes.get("dateComponents")
    if raw_date is None:
        raise ValueError("ActivitySummary is missing dateComponents")
    try:
        date_components = date.fromisoformat(raw_date).isoformat()
    except ValueError as error:
        raise ValueError(
            f"ActivitySummary has invalid dateComponents: {raw_date!r}"
        ) from error
    extra_attributes = extras(attributes, _ACTIVITY_SUMMARY_KNOWN)
    return ActivitySummary(
        summary_hash=stable_hash("activity_summary", date_components),
        date_components=date_components,
        active_energy_burned=to_number(attributes.get("activeEnergyBurned")),
        active_energy_burned_goal=to_number(attributes.get("activeEnergyBurnedGoal")),
        active_energy_burned_unit=attributes.get("activeEnergyBurnedUnit"),
        apple_exercise_time=to_number(attributes.get("appleExerciseTime")),
        apple_exercise_time_goal=to_number(attributes.get("appleExerciseTimeGoal")),
        apple_stand_hours=to_number(attributes.get("appleStandHours")),
        apple_stand_hours_goal=to_number(attributes.get("appleStandHoursGoal")),
        extra_attributes=extra_attributes,
    )


def _build_clinical_record(attributes: dict[str, str]) -> ClinicalRecord:
    extra_attributes = extras(attributes, _CLINICAL_KNOWN)
    received = parse_apple_date(attributes.get("receivedDate"))
    clinical_type = attributes.get("type")
    return ClinicalRecord(
        clinical_hash=stable_hash(_hash_attributes(attributes)),
        type_identifier=clinical_type,
        type_short=short_identifier(clinical_type),
        identifier=attributes.get("identifier"),
        source_name=attributes.get("sourceName"),
        source_url=attributes.get("sourceURL"),
        fhir_version=attributes.get("fhirVersion"),
        received_date=attributes.get("receivedDate"),
        received_ts=received.timestamp,
        resource_file_path=attributes.get("resourceFilePath"),
        attributes=attributes,
        extra_attributes=extra_attributes,
    )


def iter_apple_health_items(xml_path: Path) -> Iterator[ParsedAppleHealthItem]:
    """Stream top-level Apple Health items from an export XML file."""

    depth = 0
    root: ET.Element | None = None
    for event, element in ET.iterparse(xml_path, events=("start", "end")):
        if event == "start":
            depth += 1
            if root is None:
                root = element
                locale = element.attrib.get("locale")
                if locale:
                    yield ExportMetadata(source_tag="HealthData", entries={"locale": locale})
            continue

        if depth == 2:
            tag = local_name(element.tag)
            attributes = dict(element.attrib)
            if tag == "ExportDate":
                item: ParsedAppleHealthItem = ExportMetadata(
                    source_tag="ExportDate",
                    entries={"export_date": attributes.get("value", "")},
                )
            elif tag == "Me":
                item = ExportMetadata(source_tag="Me", entries=attributes)
            elif tag == "Record":
                item = _build_record(attributes, _metadata_models(element))
            elif tag == "Correlation":
                item = _build_correlation(element)
            elif tag == "Workout":
                item = _build_workout(element)
            elif tag == "ActivitySummary":
                item = _build_activity_summary(attributes)
            elif tag == "ClinicalRecord":
                item = _build_clinical_record(attributes)
            else:
                item = UnhandledElement(
                    element_hash=stable_hash(
                        tag,
                        _hash_attributes(attributes),
                        child_tag_counts(element),
                    ),
                    tag=tag,
                    attributes=attributes,
                    child_tags=child_tag_counts(element),
                )
            element.clear()
            if root is not None:
                root.clear()
            depth -= 1
            yield item
            continue

        depth -= 1


__all__ = ["iter_apple_health_items"]

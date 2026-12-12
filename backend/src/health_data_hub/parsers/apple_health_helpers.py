"""
Reusable helper functions for parsing Apple Health exports.

This module must remain independent of SQLite, PostgreSQL, and the
storage layer. It contains only transformations and XML utilities that
can be shared by every Apple Health parser and database backend.
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

APPLE_DATE_FORMAT = "%Y-%m-%d %H:%M:%S %z"


IDENTIFIER_PREFIXES = (
    "HKQuantityTypeIdentifier",
    "HKCategoryTypeIdentifier",
    "HKCharacteristicTypeIdentifier",
    "HKCorrelationTypeIdentifier",
    "HKWorkoutActivityType",
    "HKClinicalTypeIdentifier",
    "HKDataTypeIdentifier",
    "HKDataType",
    "HKCategoryValueSleepAnalysis",
    "HKCategoryValue",
    "HKWorkoutEventType",
)


DEVICE_KEYS = (
    "name",
    "manufacturer",
    "model",
    "hardware",
    "software",
    "localIdentifier",
    "UDIDeviceIdentifier",
)


DEVICE_FIELD_PATTERN = re.compile(
    r"(?:^|,\s*)("
    + "|".join(re.escape(key) for key in DEVICE_KEYS)
    + r"):(.*?)(?=,\s*(?:"
    + "|".join(re.escape(key) for key in DEVICE_KEYS)
    + r"):|$)"
)


DEVICE_POINTER_PATTERN = re.compile(
    r"^<+HKDevice:\s*0[xX][0-9A-Fa-f]+>,?\s*"
)


NUMBER_WITH_UNIT_PATTERN = re.compile(
    r"""
    ^\s*
    (?P<number>
        [-+]?
        (?:
            \d+(?:\.\d*)?
            |
            \.\d+
        )
        (?:[eE][-+]?\d+)?
    )
    \s*
    (?P<unit>.*?)
    \s*$
    """,
    re.VERBOSE,
)


@dataclass(frozen=True, slots=True)
class ParsedAppleDate:
    """
    Parsed components of an Apple Health date.

    Apple Health normally exports dates in this form:

        2026-07-20 11:05:15 -0500
    """

    timestamp: int | None
    local_date: str | None
    timezone_offset_minutes: int | None


@dataclass(frozen=True, slots=True)
class ParsedMeasurement:
    """
    Numeric value and optional unit extracted from a metadata string.

    Examples:

        "89.7051 degF" -> value=89.7051, unit="degF"
        "5700 %"       -> value=5700.0, unit="%"
        "72"           -> value=72.0, unit=None
    """

    value: float | None
    unit: str | None


def local_name(tag: str) -> str:
    """
    Remove an XML namespace from a tag.

    Examples:
        "{http://www.topografix.com/GPX/1/1}trkpt" -> "trkpt"
        "Record" -> "Record"
    """
    return tag.rsplit("}", 1)[-1]


def json_or_none(value: object) -> str | None:
    """
    Serialize non-empty data as stable JSON.

    Stable key ordering is important because JSON values may be included
    in hashes used for duplicate detection.
    """
    if value in (None, {}, [], "", ()):
        return None

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def to_number(value: object | None) -> float | None:
    """
    Convert a value to a float only when the complete value is numeric.

    Examples:
        "72" -> 72.0
        "89.7" -> 89.7
        "89.7 degF" -> None
    """
    if value in (None, ""):
        return None

    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def parse_number_and_unit(value: str | None) -> ParsedMeasurement:
    """
    Extract a leading numeric value and its optional unit.

    This is useful for Apple Health metadata values because metadata often
    combines the measurement and unit into one string.

    Examples:
        "89.7051 degF" -> ParsedMeasurement(89.7051, "degF")
        "5700 %"       -> ParsedMeasurement(5700.0, "%")
        "Running"      -> ParsedMeasurement(None, None)
    """
    if value in (None, ""):
        return ParsedMeasurement(value=None, unit=None)

    match = NUMBER_WITH_UNIT_PATTERN.match(value)

    if match is None:
        return ParsedMeasurement(value=None, unit=None)

    numeric_value = to_number(match.group("number"))
    unit = match.group("unit").strip() or None

    return ParsedMeasurement(
        value=numeric_value,
        unit=unit,
    )


def short_identifier(value: str | None) -> str | None:
    """
    Convert long Apple Health identifiers into readable snake_case names.

    Examples:
        HKQuantityTypeIdentifierHeartRate
            -> heart_rate

        HKWorkoutActivityTypeRunning
            -> running

        HKCategoryValueAppleStandHourStood
            -> apple_stand_hour_stood
    """
    if not value:
        return None

    shortened = value

    for prefix in IDENTIFIER_PREFIXES:
        if shortened.startswith(prefix):
            shortened = shortened[len(prefix):]
            break

    shortened = re.sub(
        r"([A-Z]+)([A-Z][a-z])",
        r"\1_\2",
        shortened,
    )

    shortened = re.sub(
        r"([a-z0-9])([A-Z])",
        r"\1_\2",
        shortened,
    )

    shortened = re.sub(
        r"[^A-Za-z0-9]+",
        "_",
        shortened,
    )

    return shortened.strip("_").lower()


def record_kind(identifier: str | None) -> str:
    """
    Classify an Apple Health record identifier.

    The returned value is intended for storage and filtering, not as a
    complete replacement for Apple's official HealthKit definitions.
    """
    if not identifier:
        return "unknown"

    if identifier.startswith("HKQuantityTypeIdentifier"):
        return "quantity"

    if identifier.startswith("HKCategoryTypeIdentifier"):
        return "category"

    if identifier.startswith("HKCharacteristicTypeIdentifier"):
        return "characteristic"

    if identifier.startswith("HKCorrelationTypeIdentifier"):
        return "correlation"

    if identifier.startswith("HKClinicalTypeIdentifier"):
        return "clinical"

    if identifier.startswith(
        (
            "HKDataTypeIdentifier",
            "HKDataType",
        )
    ):
        return "data"

    return "other"


def parse_apple_date(value: str | None) -> ParsedAppleDate:
    """
    Parse an Apple Health date into reusable components.

    Expected format:
        2026-07-20 11:05:15 -0500

    If parsing fails, the function preserves the first 10 characters as a
    possible local date when they resemble YYYY-MM-DD.
    """
    if not value:
        return ParsedAppleDate(
            timestamp=None,
            local_date=None,
            timezone_offset_minutes=None,
        )

    try:
        parsed = datetime.strptime(
            value,
            APPLE_DATE_FORMAT,
        )
    except ValueError:
        fallback_date = value[:10] if len(value) >= 10 else None

        return ParsedAppleDate(
            timestamp=None,
            local_date=fallback_date,
            timezone_offset_minutes=None,
        )

    offset = parsed.utcoffset()

    offset_minutes = (
        int(offset.total_seconds() // 60)
        if offset is not None
        else 0
    )

    return ParsedAppleDate(
        timestamp=int(parsed.timestamp()),
        local_date=parsed.date().isoformat(),
        timezone_offset_minutes=offset_minutes,
    )


def parse_iso8601_timestamp(value: str | None) -> int | None:
    """
    Parse an ISO 8601 timestamp, such as one found in a GPX route.

    Examples:
        2026-07-20T16:05:15Z
        2026-07-20T11:05:15-05:00
    """
    if not value:
        return None

    normalized = value.strip().replace("Z", "+00:00")

    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None

    return int(parsed.timestamp())


def stable_hash(*parts: object) -> str:
    """
    Create a deterministic compact hash for duplicate detection.

    BLAKE2b is used with a 16-byte digest, producing a 32-character
    hexadecimal identifier.
    """
    payload = json.dumps(
        parts,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")

    return hashlib.blake2b(
        payload,
        digest_size=16,
    ).hexdigest()


def child_metadata(element: ET.Element) -> dict[str, str]:
    """
    Collect direct MetadataEntry children from an XML element.

    Later entries with the same key replace earlier entries.
    """
    metadata: dict[str, str] = {}

    for child in element:
        if local_name(child.tag) != "MetadataEntry":
            continue

        key = child.attrib.get("key")

        if key:
            metadata[key] = child.attrib.get("value", "")

    return metadata


def extras(
    attributes: Mapping[str, str],
    known_attributes: Iterable[str],
) -> dict[str, str]:
    """
    Return XML attributes not included in the known attribute set.

    Preserving unknown attributes helps prevent data loss when Apple adds
    fields that the parser does not yet explicitly understand.
    """
    known = set(known_attributes)

    return {
        key: value
        for key, value in attributes.items()
        if key not in known
    }


def parse_device(
    raw_device: str | None,
) -> dict[str, str | None]:
    """
    Extract common fields from Apple's serialized HKDevice description.

    The normalized device serialization retains Apple's named fields while
    removing its transient process-local pointer.
    """
    values: dict[str, str | None] = {
        "name": None,
        "manufacturer": None,
        "model": None,
        "hardware": None,
        "software": None,
        "localIdentifier": None,
        "UDIDeviceIdentifier": None,
    }

    if not raw_device:
        return values

    normalized = normalize_device(raw_device)
    if normalized is None:
        return values
    if normalized.startswith("<HKDevice:"):
        normalized = normalized[len("<HKDevice:") :].strip()
    if normalized.endswith(">"):
        normalized = normalized[:-1].strip()

    for match in DEVICE_FIELD_PATTERN.finditer(normalized):
        key = match.group(1)
        parsed_value = match.group(2).strip()

        values[key] = parsed_value or None

    return values


def normalize_device(raw_device: str | None) -> str | None:
    """Remove export-unstable pointers from an HKDevice description.

    Independently generated Apple Health exports can serialize the same
    physical device with different process-local pointers, for example::

        <<HKDevice: 0x6fa31bae0>, name:Apple Watch, ...>
        <<HKDevice: 0x7bc42cdf1>, name:Apple Watch, ...>

    Those pointer values are not device identifiers. Retaining them in stable
    hashes breaks cross-export duplicate detection and retaining them as device
    lookup keys creates duplicate device rows. The useful named fields remain
    unchanged in the returned serialization.
    """

    if not raw_device:
        return None

    normalized = raw_device.strip()
    return DEVICE_POINTER_PATTERN.sub(
        "<HKDevice: ",
        normalized,
        count=1,
    )


def child_tag_counts(
    element: ET.Element,
) -> dict[str, int]:
    """
    Count direct child tags for an unhandled XML element.

    This permits the importer to record a useful summary of unknown
    structures without storing the complete XML element.
    """
    counts: Counter[str] = Counter(
        local_name(child.tag)
        for child in element
    )

    return dict(counts)


__all__ = [
    "APPLE_DATE_FORMAT",
    "ParsedAppleDate",
    "ParsedMeasurement",
    "child_metadata",
    "child_tag_counts",
    "extras",
    "json_or_none",
    "local_name",
    "normalize_device",
    "parse_apple_date",
    "parse_device",
    "parse_iso8601_timestamp",
    "parse_number_and_unit",
    "record_kind",
    "short_identifier",
    "stable_hash",
    "to_number",
]

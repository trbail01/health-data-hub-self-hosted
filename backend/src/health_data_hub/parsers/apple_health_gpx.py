from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path

from health_data_hub.models.apple_health import RoutePoint
from health_data_hub.parsers.apple_health_helpers import (
    local_name,
    parse_iso8601_timestamp,
    to_number,
)

_EXCLUDED_POINT_TAGS = {"trkpt", "ele", "time"}


def iter_gpx_points(gpx_path: Path) -> Iterator[RoutePoint]:
    """Stream GPX track points from an Apple workout route export."""

    sequence = 0
    for _event, element in ET.iterparse(gpx_path, events=("end",)):
        if local_name(element.tag) != "trkpt":
            continue

        latitude = to_number(element.attrib.get("lat"))
        longitude = to_number(element.attrib.get("lon"))
        if latitude is None or longitude is None:
            element.clear()
            continue

        elevation: float | None = None
        recorded_at: str | None = None
        extensions: dict[str, str] = {}

        for descendant in element.iter():
            name = local_name(descendant.tag)
            text = descendant.text.strip() if descendant.text else None
            if name == "ele":
                elevation = to_number(text)
            elif name == "time":
                recorded_at = text
            elif (
                descendant is not element
                and len(descendant) == 0
                and name not in _EXCLUDED_POINT_TAGS
                and text is not None
            ):
                extensions[name] = text

        yield RoutePoint(
            sequence=sequence,
            latitude=latitude,
            longitude=longitude,
            elevation=elevation,
            recorded_at=recorded_at,
            recorded_ts=parse_iso8601_timestamp(recorded_at),
            extensions=extensions,
        )
        sequence += 1
        element.clear()


__all__ = ["iter_gpx_points"]

"""Duration summaries from accumulation intervals and instantaneous model samples.

Amounts are estimates at one grid cell, not measurements along the route.
Missing coverage never becomes a dry interval or an extrapolated full total.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from health_data_hub.weather.provider import WeatherProviderError

VARIABLES = ("precipitation", "temperature_2m", "wind_speed_10m")


def summarize_series(
    payload: Mapping[str, object],
    *,
    section: str,
    resolution: int,
    start: int,
    end: int,
    provenance: dict[str, object],
    variables: tuple[str, ...] = VARIABLES,
) -> dict[str, object]:
    """Prorate preceding-interval precipitation; integrate linear temperature/wind."""
    series = payload.get(section)
    units = payload.get(f"{section}_units")
    if not isinstance(series, Mapping) or not isinstance(units, Mapping):
        raise WeatherProviderError("Open-Meteo returned an invalid summary series")
    if units.get("time") != "unixtime":
        raise WeatherProviderError("Open-Meteo returned an unexpected summary time unit")
    times = series.get("time")
    if not isinstance(times, list) or any(type(t) is not int for t in times):
        raise WeatherProviderError("Open-Meteo returned invalid summary timestamps")
    if times != sorted(set(times)) or any(t % resolution for t in times):
        raise WeatherProviderError("Open-Meteo returned duplicate or unaligned timestamps")
    values: dict[str, dict[int, float | None]] = {}
    for variable in variables:
        raw = series.get(variable)
        unit = units.get(variable)
        expected_units = {
            "precipitation": {"inch", "mm"},
            "temperature_2m": {"°F"},
            "wind_speed_10m": {"mp/h", "mph"},
        }
        if (
            not isinstance(raw, list)
            or len(raw) != len(times)
            or not isinstance(unit, str)
            or unit not in expected_units[variable]
        ):
            raise WeatherProviderError("Open-Meteo returned invalid summary values or units")
        normalized: dict[int, float | None] = {}
        for timestamp, value in zip(times, raw, strict=True):
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or (variable != "temperature_2m" and value < 0)
            ):
                raise WeatherProviderError("Open-Meteo returned invalid summary measurement")
            normalized[timestamp] = None if value is None else float(value)
        values[variable] = normalized

    result: dict[str, object] = {}
    for variable in variables:
        covered = 0
        integral = 0.0
        rates: list[float] = []
        evidence: list[dict[str, object]] = []
        for left in range(start // resolution * resolution, end, resolution):
            right = left + resolution
            a, b = max(start, left), min(end, right)
            overlap = b - a
            if variable == "precipitation":
                amount = values[variable].get(right)
                evidence.append(
                    {
                        "start_ts": left,
                        "end_ts": right,
                        "amount": amount,
                        "overlap_seconds": overlap,
                    }
                )
                if amount is not None:
                    covered += overlap
                    integral += amount * overlap / resolution
                    rates.append(amount * 3600 / resolution)
            else:
                v0, v1 = values[variable].get(left), values[variable].get(right)
                evidence.append(
                    {
                        "start_ts": left,
                        "end_ts": right,
                        "start_value": v0,
                        "end_value": v1,
                        "overlap_seconds": overlap,
                    }
                )
                if v0 is not None and v1 is not None:
                    covered += overlap
                    mean_fraction = ((a - left) + (b - left)) / (2 * resolution)
                    integral += (v0 + (v1 - v0) * mean_fraction) * overlap
        complete = covered == end - start
        component: dict[str, object] = {
            **provenance,
            "resolution_seconds": resolution,
            "covered_seconds": covered,
            "coverage_fraction": covered / (end - start),
            "complete": complete,
            "unit": units[variable],
            "intervals": evidence,
        }
        if variable == "precipitation":
            # Normalize once after integration; retain original provider amounts
            # and their source unit in the interval evidence for reproducibility.
            factor = 1 / 25.4 if units[variable] == "mm" else 1.0
            component.update(
                unit="inch",
                source_unit=units[variable],
                estimated_total=integral * factor if complete else None,
                covered_estimated_total=integral * factor if covered else None,
                max_intensity=max(rates) * factor if complete else None,
                covered_max_intensity=max(rates) * factor if rates else None,
                intensity_unit="inch/hour",
                method="preceding_interval_overlap_uniform_rate",
            )
        else:
            component.update(
                average=integral / covered if complete else None,
                covered_average=integral / covered if covered else None,
                method="linear_interpolation_time_weighted",
            )
        key = {"temperature_2m": "temperature", "wind_speed_10m": "wind_speed"}.get(
            variable, variable
        )
        result[key] = component
    return result

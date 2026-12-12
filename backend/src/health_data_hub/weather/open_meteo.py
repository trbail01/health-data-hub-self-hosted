from __future__ import annotations

import json
import math
import socket
import ssl
from collections.abc import Callable, Mapping
from dataclasses import fields, replace
from datetime import UTC, datetime, time, timedelta
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from health_data_hub.models.weather import WeatherObservation
from health_data_hub.weather.provider import WeatherDataNotAvailableError, WeatherProviderError
from health_data_hub.weather.summary import summarize_series

OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_HISTORICAL_FORECAST_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
OPEN_METEO_PROVIDER_NAME = "open-meteo"
HRRR_PRECIPITATION_MODEL = "ncep_hrrr_conus_15min"
RECENT_WEATHER_DAYS = 5
HOURLY_VARIABLES = (
    "temperature_2m",
    "relative_humidity_2m",
    "apparent_temperature",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "precipitation",
    "weather_code",
)


class OpenMeteoWeatherProvider:
    """Retrieve normalized hourly observations from Open-Meteo's APIs."""

    name = OPEN_METEO_PROVIDER_NAME

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        opener: Callable[..., Any] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be a positive finite number")
        self.timeout_seconds = timeout_seconds
        self._opener = opener or urlopen
        self._now = now or (lambda: datetime.now(UTC))

    def get_weather(
        self,
        latitude: float,
        longitude: float,
        workout_start: datetime,
        workout_end: datetime | None = None,
    ) -> WeatherObservation:
        """Keep the legacy start-hour values and add a separate duration summary."""

        _validate_coordinates(latitude, longitude)
        if workout_start.tzinfo is None or workout_start.utcoffset() is None:
            raise WeatherProviderError(
                "Workout timestamp must include a timezone",
                reason="invalid_workout_timestamp",
                retryable=False,
            )

        workout_utc = workout_start.astimezone(UTC)
        end_utc = workout_utc
        if workout_end is not None:
            if workout_end.tzinfo is None or workout_end.utcoffset() is None:
                raise WeatherProviderError("Workout end must include a timezone", retryable=False)
            end_utc = workout_end.astimezone(UTC)
            if int(end_utc.timestamp()) <= int(
                workout_utc.timestamp()
            ) or end_utc - workout_utc > timedelta(days=7):
                raise WeatherProviderError(
                    "Workout duration must be positive and at most 7 days", retryable=False
                )
        weather_ts = math.floor(workout_utc.timestamp() / 3600) * 3600
        now_utc = self._now()
        if now_utc.tzinfo is None or now_utc.utcoffset() is None:
            raise RuntimeError("Open-Meteo clock must return a timezone-aware datetime")
        now_utc = now_utc.astimezone(UTC)
        if end_utc > now_utc:
            raise WeatherDataNotAvailableError("Workout weather hour is not available yet")

        weather_date = workout_utc.date().isoformat()
        recent_cutoff = now_utc.date() - timedelta(days=RECENT_WEATHER_DAYS)
        use_recent_weather = end_utc.date() >= recent_cutoff
        endpoint = OPEN_METEO_FORECAST_URL if use_recent_weather else OPEN_METEO_ARCHIVE_URL
        endpoint_name = "forecast" if use_recent_weather else "archive"
        query = urlencode(
            {
                "latitude": latitude,
                "longitude": longitude,
                "start_date": weather_date,
                # Include the accumulation endpoint and instantaneous bracket
                # after the workout, including the following UTC day if needed.
                "end_date": (
                    datetime.fromtimestamp(math.ceil(end_utc.timestamp() / 3600) * 3600, UTC)
                    .date()
                    .isoformat()
                    if workout_end is not None
                    else weather_date
                ),
                "hourly": ",".join(HOURLY_VARIABLES),
                "temperature_unit": "fahrenheit",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "timezone": "GMT",
                "timeformat": "unixtime",
            }
        )
        request = Request(
            f"{endpoint}?{query}",
            headers={
                "Accept": "application/json",
                "User-Agent": "health-data-hub/0.1 weather-enrichment",
            },
        )

        payload = self._request_json(request, endpoint=endpoint_name)
        refresh_after_ts: int | None = None
        if use_recent_weather:
            # The archive's ERA5-family inputs can lag by five days. Keep the
            # immediately available forecast-series value, then let the
            # scheduled job replace it once the archive window is safely past.
            refresh_date = end_utc.date() + timedelta(days=RECENT_WEATHER_DAYS + 1)
            refresh_after_ts = int(datetime.combine(refresh_date, time.min, tzinfo=UTC).timestamp())
        try:
            observation = _observation_from_payload(
                payload,
                weather_ts,
                source_endpoint=endpoint_name,
                refresh_after_ts=refresh_after_ts,
            )
            observation = replace(
                observation,
                provider_metadata={
                    **observation.provider_metadata,
                    "retrieved_at": now_utc.isoformat(),
                },
            )
            if workout_end is None:
                return observation
            return replace(
                observation,
                workout_summary=self._workout_summary(
                    payload,
                    observation,
                    latitude=latitude,
                    longitude=longitude,
                    workout_start=workout_utc,
                    workout_end=end_utc,
                    now_utc=now_utc,
                ),
            )
        except WeatherProviderError as error:
            if error.endpoint is None:
                error.endpoint = endpoint_name
            raise

    def _workout_summary(
        self,
        payload: Mapping[str, object],
        observation: WeatherObservation,
        *,
        latitude: float,
        longitude: float,
        workout_start: datetime,
        workout_end: datetime,
        now_utc: datetime,
    ) -> dict[str, object]:
        """Compute duration estimates and select precipitation with best coverage."""
        start_ts, end_ts = int(workout_start.timestamp()), int(workout_end.timestamp())
        use_recent_weather = observation.provider_metadata["provisional"] is True
        endpoint_name = str(observation.provider_metadata["source_endpoint"])
        provenance: dict[str, object] = {
            "provider": self.name,
            "source_endpoint": endpoint_name,
            "model": "best_match",
            "model_identity": "provider_selected_not_reported",
            "provisional": use_recent_weather,
            "status": "provisional_model" if use_recent_weather else "historical_archive",
            "retrieved_at": now_utc.isoformat(),
        }
        components = summarize_series(
            payload,
            section="hourly",
            resolution=3600,
            start=start_ts,
            end=end_ts,
            provenance=provenance,
        )
        # A conservative opt-in region entirely within the HRRR CONUS domain;
        # this rectangle covers Nebraska and a small surrounding area.
        if 40 <= latitude <= 43.1 and -104.1 <= longitude <= -95.3:
            hrrr_endpoint = (
                OPEN_METEO_FORECAST_URL
                if use_recent_weather
                else OPEN_METEO_HISTORICAL_FORECAST_URL
            )
            hrrr_source = "forecast" if use_recent_weather else "historical_forecast"
            query = urlencode(
                {
                    "latitude": latitude,
                    "longitude": longitude,
                    "models": HRRR_PRECIPITATION_MODEL,
                    "minutely_15": "precipitation",
                    "start_minutely_15": datetime.fromtimestamp(
                        start_ts // 900 * 900, UTC
                    ).strftime("%Y-%m-%dT%H:%M"),
                    "end_minutely_15": datetime.fromtimestamp(
                        math.ceil(end_ts / 900) * 900, UTC
                    ).strftime("%Y-%m-%dT%H:%M"),
                    "precipitation_unit": "inch",
                    "timezone": "GMT",
                    "timeformat": "unixtime",
                }
            )
            hrrr_request = Request(
                f"{hrrr_endpoint}?{query}",
                headers={
                    "Accept": "application/json",
                    "User-Agent": "health-data-hub/0.1 weather-enrichment",
                },
            )
            try:
                high_resolution = self._request_json(hrrr_request, endpoint=hrrr_source)
                high_components = summarize_series(
                    high_resolution,
                    section="minutely_15",
                    resolution=900,
                    start=start_ts,
                    end=end_ts,
                    variables=("precipitation",),
                    provenance={
                        **provenance,
                        "source_endpoint": hrrr_source,
                        "model": HRRR_PRECIPITATION_MODEL,
                        "model_identity": "explicit_request",
                        "native_resolution_seconds": 900,
                        "status": (
                            "provisional_model" if use_recent_weather else "historical_forecast"
                        ),
                    },
                )
                high_precip = high_components["precipitation"]
                hourly_precip = components["precipitation"]
                assert isinstance(high_precip, dict) and isinstance(hourly_precip, dict)
                # Retain the native evidence independently of which component
                # wins on coverage, so later hourly refreshes cannot erase it.
                components["hrrr_precipitation"] = high_precip
                if high_precip["covered_seconds"] >= hourly_precip["covered_seconds"]:
                    components["precipitation"] = high_precip
                else:
                    hourly_precip["fallback_reason"] = "incomplete_hrrr_coverage"
            except WeatherProviderError as error:
                # Transport failures remain retryable and preserve existing data.
                # Unsupported/archive-unavailable HRRR may use explicit hourly fallback.
                if error.http_status not in {400, 404}:
                    raise
                precipitation = components["precipitation"]
                assert isinstance(precipitation, dict)
                precipitation["fallback_reason"] = f"hrrr_http_{error.http_status}"
        return {
            "version": 1,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "location_basis": "representative_route_point",
            "latitude": latitude,
            "longitude": longitude,
            "start_hour": {
                **provenance,
                "resolution_seconds": 3600,
                "selection": "workout_start_hour",
                **{
                    item.name: getattr(observation, item.name)
                    for item in fields(observation)
                    if item.name not in {"provider_metadata", "workout_summary"}
                },
            },
            **components,
        }

    def _request_json(self, request: Request, *, endpoint: str) -> Mapping[str, object]:
        try:
            with self._opener(request, timeout=self.timeout_seconds) as response:
                status = getattr(response, "status", None)
                if isinstance(status, int) and status >= 400:
                    raise WeatherProviderError(
                        f"Open-Meteo {endpoint} request failed with HTTP status {status}",
                        reason="http_error",
                        endpoint=endpoint,
                        retryable=_retryable_http_status(status),
                        http_status=status,
                    )
                body = response.read()
        except WeatherProviderError:
            raise
        except HTTPError as error:
            raise WeatherProviderError(
                f"Open-Meteo {endpoint} request failed with HTTP status {error.code}",
                reason="http_error",
                endpoint=endpoint,
                retryable=_retryable_http_status(error.code),
                http_status=error.code,
            ) from None
        except TimeoutError:
            raise self._timeout_error(endpoint) from None
        except socket.gaierror:
            raise WeatherProviderError(
                f"Open-Meteo {endpoint} request failed during DNS resolution",
                reason="dns_error",
                endpoint=endpoint,
            ) from None
        except ssl.SSLError:
            raise WeatherProviderError(
                f"Open-Meteo {endpoint} request failed during TLS negotiation",
                reason="tls_error",
                endpoint=endpoint,
            ) from None
        except URLError as error:
            reason = error.reason
            if isinstance(reason, TimeoutError):
                raise self._timeout_error(endpoint) from None
            if isinstance(reason, socket.gaierror):
                raise WeatherProviderError(
                    f"Open-Meteo {endpoint} request failed during DNS resolution",
                    reason="dns_error",
                    endpoint=endpoint,
                ) from None
            if isinstance(reason, ssl.SSLError):
                raise WeatherProviderError(
                    f"Open-Meteo {endpoint} request failed during TLS negotiation",
                    reason="tls_error",
                    endpoint=endpoint,
                ) from None
            raise WeatherProviderError(
                f"Open-Meteo {endpoint} request failed during network transport",
                reason="transport_error",
                endpoint=endpoint,
            ) from None
        except OSError:
            raise WeatherProviderError(
                f"Open-Meteo {endpoint} request failed during network transport",
                reason="transport_error",
                endpoint=endpoint,
            ) from None
        except Exception:  # noqa: BLE001 - custom transports use arbitrary errors
            # Custom openers can raise transport-specific exceptions. Do not
            # leak their text because it may contain the URL or coordinates.
            raise WeatherProviderError(
                f"Open-Meteo {endpoint} request failed in the HTTP transport",
                reason="transport_error",
                endpoint=endpoint,
            ) from None

        try:
            parsed = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError, TypeError):
            raise WeatherProviderError(
                f"Open-Meteo {endpoint} returned invalid JSON",
                reason="invalid_json",
                endpoint=endpoint,
            ) from None
        if not isinstance(parsed, Mapping):
            raise WeatherProviderError(
                f"Open-Meteo {endpoint} returned an invalid response",
                reason="invalid_response",
                endpoint=endpoint,
            )
        return parsed

    def _timeout_error(self, endpoint: str) -> WeatherProviderError:
        return WeatherProviderError(
            f"Open-Meteo {endpoint} request timed out after {self.timeout_seconds:g} seconds",
            reason="timeout",
            endpoint=endpoint,
            timeout_seconds=self.timeout_seconds,
        )


def _retryable_http_status(status: int) -> bool:
    return status in {408, 425, 429} or status >= 500


def _observation_from_payload(
    payload: Mapping[str, object],
    weather_ts: int,
    *,
    source_endpoint: str,
    refresh_after_ts: int | None,
) -> WeatherObservation:
    hourly = _mapping(payload, "hourly")
    hourly_units = _mapping(payload, "hourly_units")
    if _required_string(hourly_units.get("time"), "hourly_units.time") != "unixtime":
        raise WeatherProviderError(
            "Open-Meteo returned an unexpected time unit",
            reason="invalid_response",
        )
    times = _list(hourly, "time")
    normalized_times = [_required_integer(value, "hourly.time") for value in times]

    series: dict[str, list[object]] = {}
    units: dict[str, str] = {}
    for variable in HOURLY_VARIABLES:
        values = _list(hourly, variable)
        if len(values) != len(normalized_times):
            raise WeatherProviderError(
                "Open-Meteo returned mismatched hourly series",
                reason="invalid_response",
            )
        series[variable] = values
        units[variable] = _required_string(hourly_units.get(variable), "hourly_units")

    matching_indexes = [
        index for index, timestamp in enumerate(normalized_times) if timestamp == weather_ts
    ]
    if len(matching_indexes) != 1:
        raise WeatherDataNotAvailableError("Open-Meteo response did not contain one matching hour")
    index = matching_indexes[0]

    provider_metadata: dict[str, object] = {}
    _copy_string_metadata(payload, provider_metadata, "timezone")
    _copy_string_metadata(payload, provider_metadata, "timezone_abbreviation")
    _copy_integer_metadata(payload, provider_metadata, "utc_offset_seconds")
    _copy_number_metadata(payload, provider_metadata, "elevation")
    _copy_number_metadata(payload, provider_metadata, "latitude", output_key="grid_latitude")
    _copy_number_metadata(payload, provider_metadata, "longitude", output_key="grid_longitude")
    _copy_number_metadata(
        payload,
        provider_metadata,
        "generationtime_ms",
        output_key="generation_time_ms",
    )
    provider_metadata["source_endpoint"] = source_endpoint
    provider_metadata["model"] = "best_match"
    provider_metadata["model_identity"] = "provider_selected_not_reported"
    provider_metadata["resolution_seconds"] = 3600
    provider_metadata["precipitation_interval"] = "preceding_hour"
    provider_metadata["provisional"] = source_endpoint == "forecast"
    if refresh_after_ts is not None:
        provider_metadata["refresh_after_ts"] = refresh_after_ts

    weather_datetime = datetime.fromtimestamp(weather_ts, tz=UTC)
    return WeatherObservation(
        provider=OPEN_METEO_PROVIDER_NAME,
        weather_timestamp=weather_datetime.isoformat(timespec="seconds"),
        weather_ts=weather_ts,
        temperature=_optional_number(series["temperature_2m"][index], "temperature_2m"),
        temperature_unit=units["temperature_2m"],
        apparent_temperature=_optional_number(
            series["apparent_temperature"][index],
            "apparent_temperature",
        ),
        apparent_temperature_unit=units["apparent_temperature"],
        humidity=_optional_number(
            series["relative_humidity_2m"][index],
            "relative_humidity_2m",
        ),
        humidity_unit=units["relative_humidity_2m"],
        wind_speed=_optional_number(series["wind_speed_10m"][index], "wind_speed_10m"),
        wind_speed_unit=units["wind_speed_10m"],
        wind_direction=_optional_number(
            series["wind_direction_10m"][index],
            "wind_direction_10m",
        ),
        wind_direction_unit=units["wind_direction_10m"],
        wind_gusts=_optional_number(series["wind_gusts_10m"][index], "wind_gusts_10m"),
        wind_gusts_unit=units["wind_gusts_10m"],
        precipitation=_optional_number(series["precipitation"][index], "precipitation"),
        precipitation_unit=units["precipitation"],
        weather_code=_optional_integer(series["weather_code"][index], "weather_code"),
        provider_metadata=provider_metadata,
    )


def _validate_coordinates(latitude: float, longitude: float) -> None:
    if (
        isinstance(latitude, bool)
        or isinstance(longitude, bool)
        or not isinstance(latitude, (int, float))
        or not isinstance(longitude, (int, float))
        or not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        raise WeatherProviderError(
            "Workout route coordinates are invalid",
            reason="invalid_coordinates",
            retryable=False,
        )


def _mapping(payload: Mapping[str, object], key: str) -> Mapping[str, object]:
    value = payload.get(key)
    if not isinstance(value, Mapping):
        raise WeatherProviderError(
            "Open-Meteo returned an invalid response",
            reason="invalid_response",
        )
    return value


def _list(payload: Mapping[str, object], key: str) -> list[object]:
    value = payload.get(key)
    if not isinstance(value, list):
        raise WeatherProviderError(
            "Open-Meteo returned an invalid hourly series",
            reason="invalid_response",
        )
    return value


def _required_string(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise WeatherProviderError(
            f"Open-Meteo returned an invalid {field_name} value",
            reason="invalid_response_field",
        )
    return value


def _optional_number(value: object, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WeatherProviderError(
            f"Open-Meteo returned an invalid {field_name} value",
            reason="invalid_response_field",
        )
    number = float(value)
    if not math.isfinite(number):
        raise WeatherProviderError(
            f"Open-Meteo returned an invalid {field_name} value",
            reason="invalid_response_field",
        )
    return number


def _required_integer(value: object, field_name: str) -> int:
    result = _optional_integer(value, field_name)
    if result is None:
        raise WeatherProviderError(
            f"Open-Meteo returned an invalid {field_name} value",
            reason="invalid_response_field",
        )
    return result


def _optional_integer(value: object, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WeatherProviderError(
            f"Open-Meteo returned an invalid {field_name} value",
            reason="invalid_response_field",
        )
    number = float(value)
    if not math.isfinite(number) or not number.is_integer():
        raise WeatherProviderError(
            f"Open-Meteo returned an invalid {field_name} value",
            reason="invalid_response_field",
        )
    return int(number)


def _copy_string_metadata(
    payload: Mapping[str, object],
    target: dict[str, object],
    key: str,
) -> None:
    if key not in payload:
        return
    target[key] = _required_string(payload[key], key)


def _copy_integer_metadata(
    payload: Mapping[str, object],
    target: dict[str, object],
    key: str,
) -> None:
    if key not in payload:
        return
    target[key] = _required_integer(payload[key], key)


def _copy_number_metadata(
    payload: Mapping[str, object],
    target: dict[str, object],
    key: str,
    *,
    output_key: str | None = None,
) -> None:
    if key not in payload:
        return
    value = _optional_number(payload[key], key)
    if value is None:
        raise WeatherProviderError(
            f"Open-Meteo returned an invalid {key} value",
            reason="invalid_response_field",
        )
    target[output_key or key] = value


__all__ = [
    "HOURLY_VARIABLES",
    "OPEN_METEO_ARCHIVE_URL",
    "OPEN_METEO_FORECAST_URL",
    "OPEN_METEO_PROVIDER_NAME",
    "RECENT_WEATHER_DAYS",
    "OpenMeteoWeatherProvider",
]

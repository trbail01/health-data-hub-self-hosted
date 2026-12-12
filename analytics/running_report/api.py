"""Health Hub API and JSON-file input adapters."""

from __future__ import annotations

import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from .environment import resolve_tls_verify
from .models import (
    DEFAULT_LIMIT,
    DEFAULT_VO2_ENDPOINT,
    DEFAULT_VO2_LIMIT,
    WORKOUT_REQUEST_LIMIT,
    ReportError,
)


def _retry_delay(retry_after: str | None, attempt: int) -> float:
    """Honor server backoff hints, bounded to 60 seconds per retry."""
    delay = float(2 ** attempt)
    if retry_after:
        try:
            if retry_after.strip().isascii() and retry_after.strip().isdigit():
                seconds = float(retry_after.strip())
            else:
                retry_at = parsedate_to_datetime(retry_after)
                seconds = (retry_at - datetime.now(timezone.utc)).total_seconds()
            delay = max(delay, seconds)
        except (TypeError, ValueError, OverflowError):
            pass
    return min(delay, 60.0)


def extract_records(payload: Any) -> tuple[list[Mapping[str, Any]], int | None]:
    if isinstance(payload, list):
        return payload, None
    if isinstance(payload, Mapping):
        for key in ("items", "workouts", "data"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                total_value = payload.get("total")
                total = int(total_value) if isinstance(total_value, (int, float)) else None
                return candidate, total
    raise ReportError(
        "Expected the API response to be a JSON list or an object containing "
        "an items, workouts, or data list."
    )


def _api_url(
    api_url: str, endpoint: str, query_parameters: Mapping[str, Any]
) -> str:
    base = api_url.strip().rstrip("/")
    if not base:
        raise ReportError("HEALTH_API_URL is empty.")
    if base.endswith(endpoint):
        target = base
    else:
        target = f"{base}/{endpoint.lstrip('/')}"

    parts = urlsplit(target)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ReportError("HEALTH_API_URL must be an absolute http:// or https:// URL.")
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update({key: str(value) for key, value in query_parameters.items()})
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def _request_json(
    url: str,
    token: str,
    *,
    timeout: float,
    tls_verify: bool | str,
    warn_insecure: bool = True,
) -> Any:
    if not token.strip():
        raise ReportError("HEALTH_API_TOKEN is empty.")
    if urlsplit(url).scheme == "https" and tls_verify is False and warn_insecure:
        print(
            "warning: TLS certificate verification is disabled; use only for "
            "temporary diagnostics on a trusted development network.",
            file=sys.stderr,
        )
    try:
        for attempt in range(1, 5):
            response = requests.get(
                url,
                headers={
                    "Authorization": f"Bearer {token.strip()}",
                    "Accept": "application/json",
                    "User-Agent": "health-hub-running-report/1.0",
                },
                timeout=timeout,
                verify=tls_verify,
            )
            if response.status_code not in {502, 503, 504} or attempt == 4:
                break
            delay = _retry_delay(response.headers.get("Retry-After"), attempt)
            print(
                f"warning: Health API returned HTTP {response.status_code} for "
                f"{urlsplit(url).path}; retrying in {delay:g}s "
                f"(attempt {attempt + 1}/4).",
                file=sys.stderr,
            )
            response.close()
            time.sleep(delay)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.SSLError as exc:
        raise ReportError(
            "The Python environment could not verify the Health API certificate. "
            "The certificate may still be valid in a browser or host trust store. "
            "Install/update this environment's CA certificates or set "
            "HEALTH_API_CA_BUNDLE to a trusted PEM bundle."
        ) from exc
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        raise ReportError(f"Health API returned HTTP {status} for {url}.") from exc
    except requests.exceptions.JSONDecodeError as exc:
        raise ReportError("Health API response was not valid JSON.") from exc
    except requests.exceptions.RequestException as exc:
        raise ReportError(f"Could not reach the Health API at {url}: {exc}.") from exc


def fetch_workouts(
    api_url: str,
    token: str,
    *,
    endpoint: str,
    start_date: date,
    end_date: date,
    limit: int,
    timeout: float,
    verify_tls: bool = True,
    ca_bundle: Path | None = None,
) -> tuple[list[Mapping[str, Any]], int | None]:
    if limit < 1 or limit > DEFAULT_LIMIT:
        raise ReportError(f"Workout API limit must be between 1 and {DEFAULT_LIMIT}.")
    if start_date > end_date:
        raise ReportError("Workout API start date must not be after the end date.")

    tls_verify = resolve_tls_verify(verify_tls, ca_bundle)
    request_limit = min(limit, WORKOUT_REQUEST_LIMIT)
    combined_records: list[Mapping[str, Any]] = []
    range_totals: list[int | None] = []
    first_request = True
    for month_start, month_end in _monthly_ranges(start_date, end_date):
        monthly_records, monthly_total = _fetch_workout_range(
            api_url,
            token,
            endpoint=endpoint,
            start_date=month_start,
            end_date=month_end,
            limit=request_limit,
            timeout=timeout,
            tls_verify=tls_verify,
            warn_insecure=first_request,
        )
        first_request = False
        combined_records.extend(monthly_records)
        range_totals.append(monthly_total)

    source_total = (
        sum(total for total in range_totals if total is not None)
        if range_totals and all(total is not None for total in range_totals)
        else None
    )
    return _sort_and_deduplicate_workouts(combined_records), source_total


def _fetch_workout_range(
    api_url: str,
    token: str,
    *,
    endpoint: str,
    start_date: date,
    end_date: date,
    limit: int,
    timeout: float,
    tls_verify: bool | str,
    warn_insecure: bool,
) -> tuple[list[Mapping[str, Any]], int | None]:
    url = _api_url(
        api_url,
        endpoint,
        {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "limit": limit,
        },
    )
    payload = _request_json(
        url,
        token,
        timeout=timeout,
        tls_verify=tls_verify,
        warn_insecure=warn_insecure,
    )
    records, source_total = extract_records(payload)
    response_may_be_capped = len(records) >= limit or (
        source_total is not None and source_total > len(records)
    )
    if not response_may_be_capped:
        return records, source_total

    if start_date == end_date:
        date_label = start_date.isoformat()
        raise ReportError(
            f"Health API returned at least {limit} workouts for {date_label}; "
            "the report cannot verify a complete result for that date."
        )

    midpoint = start_date + timedelta(days=(end_date - start_date).days // 2)
    left_records, left_total = _fetch_workout_range(
        api_url,
        token,
        endpoint=endpoint,
        start_date=start_date,
        end_date=midpoint,
        limit=limit,
        timeout=timeout,
        tls_verify=tls_verify,
        warn_insecure=False,
    )
    right_records, right_total = _fetch_workout_range(
        api_url,
        token,
        endpoint=endpoint,
        start_date=midpoint + timedelta(days=1),
        end_date=end_date,
        limit=limit,
        timeout=timeout,
        tls_verify=tls_verify,
        warn_insecure=False,
    )
    combined_total = (
        left_total + right_total
        if left_total is not None and right_total is not None
        else None
    )
    return left_records + right_records, combined_total


def _monthly_ranges(start_date: date, end_date: date) -> list[tuple[date, date]]:
    ranges: list[tuple[date, date]] = []
    current = start_date
    while current <= end_date:
        if current.month == 12:
            next_month = date(current.year + 1, 1, 1)
        else:
            next_month = date(current.year, current.month + 1, 1)
        month_end = min(end_date, next_month - timedelta(days=1))
        ranges.append((current, month_end))
        current = month_end + timedelta(days=1)
    return ranges


def _sort_and_deduplicate_workouts(
    records: Iterable[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    by_workout_id: dict[str, Mapping[str, Any]] = {}
    records_without_id: list[tuple[int, Mapping[str, Any]]] = []
    for index, record in enumerate(records):
        workout_id = record.get("workout_id")
        if workout_id is None or workout_id == "":
            records_without_id.append((index, record))
        else:
            by_workout_id[str(workout_id)] = record

    merged = list(by_workout_id.values()) + [record for _, record in records_without_id]
    return sorted(
        merged,
        key=lambda record: (
            str(record.get("local_date") or ""),
            str(record.get("start_date") or ""),
            str(record.get("workout_id") or ""),
        ),
    )


def fetch_vo2_records(
    api_url: str,
    token: str,
    *,
    start_date: date,
    end_date: date,
    timeout: float,
    verify_tls: bool = True,
    ca_bundle: Path | None = None,
    endpoint: str = DEFAULT_VO2_ENDPOINT,
) -> list[Any]:
    tls_verify = resolve_tls_verify(verify_tls, ca_bundle)
    filters: dict[str, Any] = {
        "type_short": "vo2_max",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "limit": DEFAULT_VO2_LIMIT,
    }
    records: list[Any] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    first_page = True

    while True:
        parameters = dict(filters)
        if cursor is not None:
            parameters["cursor"] = cursor
        url = _api_url(api_url, endpoint, parameters)
        payload = _request_json(
            url,
            token,
            timeout=timeout,
            tls_verify=tls_verify,
            warn_insecure=first_page,
        )
        first_page = False
        if not isinstance(payload, Mapping) or not isinstance(payload.get("items"), list):
            raise ReportError(
                "Expected the VO2-max API response to contain an items list."
            )
        records.extend(payload["items"])

        next_cursor = payload.get("next_cursor")
        if next_cursor is None:
            return records
        cursor = str(next_cursor)
        if cursor in seen_cursors:
            raise ReportError("VO2-max API returned a repeated pagination cursor.")
        seen_cursors.add(cursor)


def load_json_file(path: Path) -> tuple[list[Mapping[str, Any]], int | None]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ReportError(f"Input JSON file does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ReportError(f"Input JSON is invalid: {exc}") from exc
    return extract_records(payload)

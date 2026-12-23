"""Command-line orchestration and atomic report output."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .api import fetch_vo2_records, fetch_workouts, load_json_file
from .environment import load_env_file, parse_boolean_setting
from .empty_report import build_empty_report
from .metrics import select_report_period, subtract_calendar_months
from .models import (
    DEFAULT_ENDPOINT,
    DEFAULT_LIMIT,
    DEFAULT_OUTPUT,
    DEFAULT_PERIOD_GAP_DAYS,
    DEFAULT_RECENT_COUNT,
    DEFAULT_VO2_LOOKBACK_MONTHS,
    ReportError,
)
from .normalization import normalize_runs, normalize_vo2_measurements
from .rendering import build_report

def distance_coverage_notice(report: str, count: int) -> str:
    if not count:
        return report
    message = (
        f"{count} returned running workout(s) have no recorded distance and are excluded "
        "from all dashboard calculations, including run counts, streaks and totals. "
        "The original workouts remain stored. Statistics describe only runs with recorded distance."
    )
    print(f"Report coverage: {message}")
    notice = f'<div role="status" style="margin:18px 0;padding:16px;border-radius:12px;background:#fff7e7;color:#634817;font-size:.9rem">{message}</div>'
    return report.replace('</section>', '</section>' + notice, 1)

def write_atomic(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, text=True
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(contents)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must use YYYY-MM-DD") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a private, self-contained running-stats HTML report."
    )
    parser.add_argument(
        "--input-json",
        type=Path,
        help="Read workouts from JSON instead of calling the Health Hub API.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=f"Output HTML path (default: RUN_REPORT_OUTPUT or {DEFAULT_OUTPUT}).",
    )
    parser.add_argument(
        "--recent-count",
        type=positive_integer,
        default=DEFAULT_RECENT_COUNT,
        help=f"Rows in the recent-runs table (default: {DEFAULT_RECENT_COUNT}).",
    )
    parser.add_argument("--title", help="Report title (default: RUN_REPORT_TITLE).")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--since",
        type=iso_date,
        help="Include workouts on or after YYYY-MM-DD (or set RUN_REPORT_SINCE).",
    )
    scope.add_argument(
        "--all-history",
        action="store_true",
        help="Include every workout in the fetched six-month window.",
    )
    parser.add_argument(
        "--period-gap-days",
        type=positive_integer,
        default=None,
        help=(
            "Gap that starts a new running block "
            f"(default: RUN_REPORT_GAP_DAYS or {DEFAULT_PERIOD_GAP_DAYS})."
        ),
    )
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help=argparse.SUPPRESS)
    parser.add_argument("--timeout", type=float, default=30.0, help=argparse.SUPPRESS)
    tls = parser.add_mutually_exclusive_group()
    tls.add_argument(
        "--ca-bundle",
        type=Path,
        help="PEM CA bundle used to verify the Health API certificate.",
    )
    tls.add_argument(
        "--insecure",
        action="store_true",
        help="Disable TLS verification for temporary development only.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    report_date: date | None = None,
    fetch_workouts_fn: Callable[..., tuple[list[Mapping[str, Any]], int | None]] = fetch_workouts,
    fetch_vo2_records_fn: Callable[..., list[Any]] = fetch_vo2_records,
) -> int:
    try:
        load_env_file(Path(".env"))
        args = build_parser().parse_args(argv)
        effective_report_date = report_date or datetime.now().astimezone().date()
        vo2_period_start = subtract_calendar_months(
            effective_report_date, DEFAULT_VO2_LOOKBACK_MONTHS
        )
        output = args.output or Path(os.getenv("RUN_REPORT_OUTPUT", DEFAULT_OUTPUT))
        title = args.title or os.getenv("RUN_REPORT_TITLE", "Running Stats")

        if args.input_json:
            records, source_total = load_json_file(args.input_json)
            vo2_records: list[Any] = []
            configured_limit = None
        else:
            api_url = os.getenv("HEALTH_API_URL")
            api_token = os.getenv("HEALTH_API_TOKEN")
            if not api_url or not api_token:
                raise ReportError(
                    "Set HEALTH_API_URL and HEALTH_API_TOKEN in .env or the process "
                    "environment, or use --input-json."
                )
            verify_tls = False if args.insecure else parse_boolean_setting(
                os.getenv("HEALTH_API_TLS_VERIFY", "true"),
                "HEALTH_API_TLS_VERIFY",
            )
            ca_bundle_setting = args.ca_bundle or (
                Path(os.environ["HEALTH_API_CA_BUNDLE"])
                if os.getenv("HEALTH_API_CA_BUNDLE")
                else None
            )
            if not verify_tls and ca_bundle_setting is not None:
                raise ReportError(
                    "Choose certificate verification with HEALTH_API_CA_BUNDLE or "
                    "disabled verification, not both."
                )
            records, source_total = fetch_workouts_fn(
                api_url,
                api_token,
                endpoint=args.endpoint,
                start_date=vo2_period_start,
                end_date=effective_report_date,
                limit=DEFAULT_LIMIT,
                timeout=args.timeout,
                verify_tls=verify_tls,
                ca_bundle=ca_bundle_setting,
            )
            vo2_records = fetch_vo2_records_fn(
                api_url,
                api_token,
                start_date=vo2_period_start,
                end_date=effective_report_date,
                timeout=args.timeout,
                verify_tls=verify_tls,
                ca_bundle=ca_bundle_setting,
            )
            configured_limit = None

        missing_distance: list[date] = []
        all_runs = normalize_runs(records, missing_distance=missing_distance) if records else []
        vo2_measurements = normalize_vo2_measurements(
            vo2_records,
            start_date=vo2_period_start,
            end_date=effective_report_date,
        )
        if args.all_history:
            since = None
            gap_days = None
        else:
            since_setting = args.since or (
                iso_date(os.environ["RUN_REPORT_SINCE"])
                if os.getenv("RUN_REPORT_SINCE")
                else None
            )
            since = since_setting
            gap_days = args.period_gap_days or positive_integer(
                os.getenv("RUN_REPORT_GAP_DAYS", str(DEFAULT_PERIOD_GAP_DAYS))
            )
        if not all_runs:
            report = build_empty_report(title, vo2_measurements, vo2_period_start, effective_report_date)
            if missing_distance:
                report = report.replace("No running workouts yet", "No running workouts with recorded distance")
                report = report.replace("No running workouts were returned for", "No running workouts with recorded distance were returned for")
            report = distance_coverage_notice(report, len(missing_distance))
            write_atomic(output.resolve(), report)
            print(f"Wrote empty-workout dashboard with {len(vo2_measurements)} VO2-max measurements to {output.resolve()}")
            return 0
        runs = select_report_period(all_runs, since=since, gap_days=gap_days)
        excluded_runs = len(all_runs) - len(runs)
        displayed_period_start = (
            max(since, vo2_period_start) if since is not None else None
        )
        report = build_report(
            runs,
            title=title,
            recent_count=args.recent_count,
            period_start=displayed_period_start,
            configured_limit=configured_limit,
            source_total=source_total,
            source_count=len(records),
            excluded_runs=excluded_runs,
            vo2_measurements=vo2_measurements,
            report_date=effective_report_date,
        )
        report = distance_coverage_notice(report, len(missing_distance))
        write_atomic(output.resolve(), report)
        scope_message = f"; excluded {excluded_runs} earlier" if excluded_runs else ""
        print(
            f"Wrote {len(runs)} runs and {len(vo2_measurements)} VO2-max measurements"
            f"{scope_message} to {output.resolve()}"
        )
        return 0
    except (ReportError, ValueError, argparse.ArgumentTypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

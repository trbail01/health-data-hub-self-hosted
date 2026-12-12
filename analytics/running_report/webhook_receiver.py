"""Authenticated webhook receiver for durable running-report refresh requests."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import UUID

from .refresh import RefreshCoordinator, RefreshState, ReplayedEventError, _mode

LOGGER = logging.getLogger(__name__)
WEBHOOK_PATH = "/internal/webhooks/workouts-updated"
MAX_BODY_BYTES = 8 * 1024
EXPECTED_KEYS = {
    "change_type",
    "changed_count",
    "event",
    "event_id",
    "source",
    "timestamp",
}


class WebhookProcessor:
    def __init__(
        self,
        *,
        secret: str,
        state: RefreshState,
        wake: Callable[[], None],
        max_skew_seconds: int = 300,
    ) -> None:
        if len(secret.encode("utf-8")) < 32:
            raise ValueError("RUNNING_WEBHOOK_SECRET must contain at least 32 bytes")
        self._secret = secret.encode("utf-8")
        self.state = state
        self.wake = wake
        self.max_skew_seconds = max_skew_seconds

    def process(
        self,
        *,
        path: str,
        headers: Mapping[str, str],
        body: bytes,
        now: int | None = None,
    ) -> tuple[int, dict[str, Any]]:
        if path != WEBHOOK_PATH:
            return 404, {"detail": "Not found"}
        lowered = {key.lower(): value for key, value in headers.items()}
        if lowered.get("content-type", "").split(";", 1)[0].strip() != "application/json":
            return 415, {"detail": "Content-Type must be application/json"}
        timestamp_text = lowered.get("x-healthhub-timestamp", "")
        signature_text = lowered.get("x-healthhub-signature", "")
        try:
            signed_at = int(timestamp_text)
        except ValueError:
            return 401, {"detail": "Unauthorized"}
        current_time = int(time.time()) if now is None else now
        if abs(current_time - signed_at) > self.max_skew_seconds:
            return 401, {"detail": "Unauthorized"}
        expected_signature = hmac.new(
            self._secret,
            timestamp_text.encode("ascii") + b"." + body,
            hashlib.sha256,
        ).hexdigest()
        if not signature_text.startswith("v1=") or not hmac.compare_digest(
            signature_text[3:], expected_signature
        ):
            return 401, {"detail": "Unauthorized"}
        try:
            payload = json.loads(body)
            self._validate_payload(payload, now=current_time)
        except (json.JSONDecodeError, TypeError, ValueError):
            return 400, {"detail": "Invalid event"}
        try:
            generation = self.state.request(payload["event_id"], received_at=current_time)
        except ReplayedEventError:
            return 409, {"detail": "Event already received"}
        self.wake()
        LOGGER.info("Accepted running analytics event %s", payload["event_id"])
        return 202, {"status": "accepted", "generation": generation}

    def _validate_payload(self, payload: Any, *, now: int) -> None:
        if not isinstance(payload, dict) or set(payload) != EXPECTED_KEYS:
            raise ValueError("Unexpected event shape")
        UUID(payload["event_id"])
        if payload["event"] != "running_workouts_changed":
            raise ValueError("Unexpected event")
        if payload["source"] != "health-data-hub":
            raise ValueError("Unexpected source")
        if payload["change_type"] not in {"upsert", "delete", "mixed"}:
            raise ValueError("Unexpected change type")
        changed_count = payload["changed_count"]
        if isinstance(changed_count, bool) or not isinstance(changed_count, int):
            raise TypeError("Invalid changed count")
        if changed_count < 1:
            raise ValueError("Invalid changed count")
        event_time = datetime.fromisoformat(payload["timestamp"].replace("Z", "+00:00"))
        if event_time.tzinfo is None:
            raise ValueError("Event timestamp must be timezone-aware")
        event_seconds = int(event_time.astimezone(timezone.utc).timestamp())
        if abs(now - event_seconds) > self.max_skew_seconds:
            raise ValueError("Stale event")


class RefreshWorker:
    def __init__(
        self,
        coordinator: RefreshCoordinator,
        *,
        debounce_seconds: float,
        retry_seconds: float,
    ) -> None:
        self.coordinator = coordinator
        self.debounce_seconds = debounce_seconds
        self.retry_seconds = retry_seconds
        self._wake = threading.Event()
        self._stop = threading.Event()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def serve(self) -> None:
        while not self._stop.is_set():
            if not self.coordinator.state.snapshot().pending:
                self._wake.wait()
                self._wake.clear()
                if self._stop.is_set():
                    return
            while self._wake.wait(self.debounce_seconds):
                self._wake.clear()
                if self._stop.is_set():
                    return
            result = self.coordinator.run_once()
            if result not in {None, 0} and self._stop.wait(self.retry_seconds):
                return


class WebhookServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], processor: WebhookProcessor) -> None:
        self.processor = processor
        super().__init__(address, WebhookRequestHandler)


class WebhookRequestHandler(BaseHTTPRequestHandler):
    server: WebhookServer
    server_version = "HealthHubWebhook/1"

    def do_POST(self) -> None:
        try:
            content_length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._respond(400, {"detail": "Invalid Content-Length"})
            return
        if content_length < 1 or content_length > MAX_BODY_BYTES:
            self._respond(413, {"detail": "Invalid request size"})
            return
        body = self.rfile.read(content_length)
        status, payload = self.server.processor.process(
            path=self.path,
            headers=self.headers,
            body=body,
        )
        self._respond(status, payload)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._respond(200, {"status": "ok"})
        else:
            self._respond(404, {"detail": "Not found"})

    def _respond(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        LOGGER.info("Webhook HTTP %s", format % args)


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def _nonnegative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Receive authenticated report refresh events.")
    parser.add_argument(
        "--bind",
        default=os.getenv("RUNNING_WEBHOOK_BIND_ADDRESS", "127.0.0.1"),
    )
    parser.add_argument(
        "--port",
        type=_positive_int,
        default=os.getenv("RUNNING_WEBHOOK_PORT", "8091"),
    )
    parser.add_argument("--state-db", type=Path, required=True)
    parser.add_argument("--lock-file", type=Path, required=True)
    parser.add_argument("--published-file", type=Path)
    parser.add_argument("--published-mode", type=_mode)
    parser.add_argument(
        "--max-skew",
        type=_positive_int,
        default=os.getenv("RUNNING_WEBHOOK_MAX_SKEW_SECONDS", "300"),
    )
    parser.add_argument(
        "--debounce",
        type=_nonnegative_float,
        default=os.getenv("RUNNING_WEBHOOK_DEBOUNCE_SECONDS", "45"),
    )
    parser.add_argument(
        "--retry-delay",
        type=_nonnegative_float,
        default=os.getenv("RUNNING_WEBHOOK_RETRY_SECONDS", "60"),
    )
    parser.add_argument("command", nargs=argparse.REMAINDER)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    secret = os.getenv("RUNNING_WEBHOOK_SECRET")
    if not secret:
        raise SystemExit("RUNNING_WEBHOOK_SECRET is required")
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    state = RefreshState(args.state_db)
    coordinator = RefreshCoordinator(
        state=state,
        lock_path=args.lock_file,
        command=command,
        published_file=args.published_file,
        published_mode=args.published_mode,
    )
    worker = RefreshWorker(
        coordinator,
        debounce_seconds=args.debounce,
        retry_seconds=args.retry_delay,
    )
    processor = WebhookProcessor(
        secret=secret,
        state=state,
        wake=worker.wake,
        max_skew_seconds=args.max_skew,
    )
    worker_thread = threading.Thread(
        target=worker.serve,
        name="running-report-refresh",
        daemon=True,
    )
    worker_thread.start()
    server = WebhookServer((args.bind, args.port), processor)
    LOGGER.info("Listening for running-report webhooks on %s:%s", args.bind, args.port)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        worker.stop()
        worker_thread.join(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

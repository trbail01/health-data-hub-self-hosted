"""Post-commit notification client for running-report regeneration."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from health_data_hub.api.settings import ApiSettings

LOGGER = logging.getLogger(__name__)
SIGNATURE_HEADER = "X-HealthHub-Signature"
TIMESTAMP_HEADER = "X-HealthHub-Timestamp"


@dataclass(frozen=True, slots=True)
class RunningAnalyticsEvent:
    event_id: str
    timestamp: str
    change_type: str
    changed_count: int

    @classmethod
    def create(cls, *, change_type: str, changed_count: int) -> RunningAnalyticsEvent:
        return cls(
            event_id=str(uuid4()),
            timestamp=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            change_type=change_type,
            changed_count=changed_count,
        )

    def body(self) -> bytes:
        payload = {
            "change_type": self.change_type,
            "changed_count": self.changed_count,
            "event": "running_workouts_changed",
            "event_id": self.event_id,
            "source": "health-data-hub",
            "timestamp": self.timestamp,
        }
        return json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> int:
    request = Request(url, data=body, headers=headers, method="POST")
    with build_opener(_RejectRedirects()).open(request, timeout=timeout) as response:
        response.read(1024)
        return int(response.status)


Sender = Callable[[str, bytes, dict[str, str], float], int]
Sleeper = Callable[[float], None]


class RunningAnalyticsWebhook:
    """Deliver one HMAC-authenticated, retry-bounded refresh notification."""

    def __init__(
        self,
        *,
        url: str,
        secret: str,
        timeout_seconds: float = 3,
        attempts: int = 3,
        sender: Sender = _post,
        sleeper: Sleeper = time.sleep,
    ) -> None:
        self.url = url
        self._secret = secret.encode("utf-8")
        self.timeout_seconds = timeout_seconds
        self.attempts = attempts
        self._sender = sender
        self._sleeper = sleeper

    @classmethod
    def from_settings(cls, settings: ApiSettings) -> RunningAnalyticsWebhook | None:
        if settings.running_webhook_url is None or settings.running_webhook_secret is None:
            return None
        return cls(
            url=settings.running_webhook_url,
            secret=settings.running_webhook_secret,
            timeout_seconds=settings.running_webhook_timeout_seconds,
            attempts=settings.running_webhook_attempts,
        )

    @classmethod
    def from_environment(cls) -> RunningAnalyticsWebhook | None:
        """Build from only webhook variables for the standalone weather service."""

        url = os.getenv("HEALTH_API_RUNNING_WEBHOOK_URL") or None
        secret = os.getenv("HEALTH_API_RUNNING_WEBHOOK_SECRET") or None
        if url is None and secret is None:
            return None
        if url is None or secret is None:
            raise ValueError("Running analytics webhook URL and secret must be set together")

        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Running analytics webhook URL must be an HTTP(S) URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Running analytics webhook URL contains a prohibited component")
        if parsed.path != "/internal/webhooks/workouts-updated":
            raise ValueError("Running analytics webhook URL has an unexpected path")
        allow_http = _environment_boolean("HEALTH_API_RUNNING_WEBHOOK_ALLOW_HTTP", False)
        if parsed.scheme != "https" and not allow_http:
            raise ValueError("HTTP running analytics webhooks require explicit opt-in")
        if len(secret.encode("utf-8")) < 32:
            raise ValueError("Running analytics webhook secret must contain at least 32 bytes")

        timeout_seconds = _environment_positive_float(
            "HEALTH_API_RUNNING_WEBHOOK_TIMEOUT_SECONDS",
            3.0,
        )
        attempts = _environment_positive_integer(
            "HEALTH_API_RUNNING_WEBHOOK_ATTEMPTS",
            3,
        )
        if attempts > 5:
            raise ValueError("Running analytics webhook attempts cannot exceed 5")
        return cls(
            url=url,
            secret=secret,
            timeout_seconds=timeout_seconds,
            attempts=attempts,
        )

    def deliver(self, event: RunningAnalyticsEvent) -> bool:
        body = event.body()
        signed_at = str(int(time.time()))
        signature = hmac.new(
            self._secret,
            signed_at.encode("ascii") + b"." + body,
            hashlib.sha256,
        ).hexdigest()
        headers = {
            "Content-Type": "application/json",
            SIGNATURE_HEADER: f"v1={signature}",
            TIMESTAMP_HEADER: signed_at,
            "User-Agent": "health-data-hub-webhook/1",
        }

        for attempt in range(1, self.attempts + 1):
            try:
                status_code = self._sender(self.url, body, headers, self.timeout_seconds)
                if 200 <= status_code < 300 or status_code == 409:
                    LOGGER.info(
                        "Delivered running analytics event %s (%s change(s))",
                        event.event_id,
                        event.changed_count,
                    )
                    return True
                retryable = status_code == 429 or status_code >= 500
                error_text = f"HTTP {status_code}"
            except HTTPError as error:
                if error.code == 409:
                    LOGGER.info(
                        "Running analytics event %s was already accepted",
                        event.event_id,
                    )
                    return True
                retryable = error.code == 429 or error.code >= 500
                error_text = f"HTTP {error.code}"
            except (URLError, TimeoutError, OSError) as error:
                retryable = True
                error_text = type(error).__name__

            if not retryable or attempt == self.attempts:
                LOGGER.error(
                    "Running analytics event %s delivery failed after %s attempt(s): %s",
                    event.event_id,
                    attempt,
                    error_text,
                )
                return False
            LOGGER.warning(
                "Running analytics event %s delivery attempt %s failed: %s",
                event.event_id,
                attempt,
                error_text,
            )
            self._sleeper(float(2 ** (attempt - 1)))
        return False


def _environment_boolean(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    normalized = raw_value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false")


def _environment_positive_float(name: str, default: float) -> float:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        value = float(raw_value)
    except ValueError as error:
        raise ValueError(f"{name} must be a number") from error
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _environment_positive_integer(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        value = int(raw_value)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


__all__ = [
    "SIGNATURE_HEADER",
    "TIMESTAMP_HEADER",
    "RunningAnalyticsEvent",
    "RunningAnalyticsWebhook",
]

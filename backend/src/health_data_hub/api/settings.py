from __future__ import annotations

import math
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

ENV_DATABASE_URL = "HEALTH_API_DATABASE_URL"
ENV_TOKEN = "HEALTH_API_TOKEN"
ENV_SYNC_DATABASE_URL = "HEALTH_API_SYNC_DATABASE_URL"
ENV_SYNC_TOKEN = "HEALTH_API_SYNC_TOKEN"
ENV_POOL_MIN_SIZE = "HEALTH_API_POOL_MIN_SIZE"
ENV_POOL_MAX_SIZE = "HEALTH_API_POOL_MAX_SIZE"
ENV_POOL_TIMEOUT = "HEALTH_API_POOL_TIMEOUT"
ENV_STATEMENT_TIMEOUT_MS = "HEALTH_API_STATEMENT_TIMEOUT_MS"
ENV_WEATHER_PROVIDER = "HEALTH_API_WEATHER_PROVIDER"
ENV_WEATHER_ENRICHMENT_ENABLED = "HEALTH_API_WEATHER_ENRICHMENT_ENABLED"
ENV_WEATHER_TIMEOUT = "HEALTH_API_WEATHER_TIMEOUT_SECONDS"
ENV_RUNNING_WEBHOOK_URL = "HEALTH_API_RUNNING_WEBHOOK_URL"
ENV_RUNNING_WEBHOOK_SECRET = "HEALTH_API_RUNNING_WEBHOOK_SECRET"
ENV_RUNNING_WEBHOOK_ALLOW_HTTP = "HEALTH_API_RUNNING_WEBHOOK_ALLOW_HTTP"
ENV_RUNNING_WEBHOOK_TIMEOUT = "HEALTH_API_RUNNING_WEBHOOK_TIMEOUT_SECONDS"
ENV_RUNNING_WEBHOOK_ATTEMPTS = "HEALTH_API_RUNNING_WEBHOOK_ATTEMPTS"


def _positive_int(name: str, default: int) -> int:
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


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Required environment variable {name} is not set")
    return value


def _positive_float(name: str, default: float) -> float:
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


def _boolean(name: str, default: bool = False) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    normalized = raw_value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false")


@dataclass(frozen=True, slots=True)
class ApiSettings:
    """Validated runtime settings for read access and optional workout sync."""

    database_url: str
    bearer_token: str
    sync_database_url: str | None = None
    sync_token: str | None = None
    pool_min_size: int = 1
    pool_max_size: int = 4
    pool_timeout: int = 5
    statement_timeout_ms: int = 15_000
    weather_provider: str = "open-meteo"
    weather_enrichment_enabled: bool = False
    weather_timeout_seconds: float = 10.0
    running_webhook_url: str | None = None
    running_webhook_secret: str | None = None
    running_webhook_allow_http: bool = False
    running_webhook_timeout_seconds: int = 3
    running_webhook_attempts: int = 3

    def __post_init__(self) -> None:
        if not self.database_url.startswith(("postgresql://", "postgresql+psycopg://")):
            raise ValueError("HEALTH_API_DATABASE_URL must be a PostgreSQL URL")
        if len(self.bearer_token) < 32:
            raise ValueError("HEALTH_API_TOKEN must contain at least 32 characters")
        if (self.sync_database_url is None) != (self.sync_token is None):
            raise ValueError(
                "HEALTH_API_SYNC_DATABASE_URL and HEALTH_API_SYNC_TOKEN must be set together"
            )
        if self.sync_database_url is not None and not self.sync_database_url.startswith(
            ("postgresql://", "postgresql+psycopg://")
        ):
            raise ValueError("HEALTH_API_SYNC_DATABASE_URL must be a PostgreSQL URL")
        if self.sync_token is not None and len(self.sync_token) < 32:
            raise ValueError("HEALTH_API_SYNC_TOKEN must contain at least 32 characters")
        if self.sync_token is not None and self.sync_token == self.bearer_token:
            raise ValueError("HEALTH_API_SYNC_TOKEN must differ from HEALTH_API_TOKEN")
        if self.pool_min_size <= 0:
            raise ValueError("API pool minimum size must be greater than zero")
        if self.pool_max_size < self.pool_min_size:
            raise ValueError("API pool maximum size must be at least the minimum size")
        if self.pool_max_size > 4:
            raise ValueError("API pool maximum size cannot exceed 4")
        if self.pool_timeout <= 0:
            raise ValueError("API pool timeout must be greater than zero")
        if self.statement_timeout_ms <= 0:
            raise ValueError("API statement timeout must be greater than zero")
        normalized_weather_provider = self.weather_provider.strip()
        if not normalized_weather_provider:
            raise ValueError("HEALTH_API_WEATHER_PROVIDER must not be blank")
        object.__setattr__(self, "weather_provider", normalized_weather_provider)
        if not math.isfinite(self.weather_timeout_seconds) or self.weather_timeout_seconds <= 0:
            raise ValueError("Weather timeout must be greater than zero")
        if self.weather_enrichment_enabled and self.sync_database_url is None:
            raise ValueError(
                "Event-driven weather enrichment requires HEALTH_API_SYNC_DATABASE_URL"
            )
        if (self.running_webhook_url is None) != (self.running_webhook_secret is None):
            raise ValueError(
                "HEALTH_API_RUNNING_WEBHOOK_URL and HEALTH_API_RUNNING_WEBHOOK_SECRET "
                "must be set together"
            )
        if self.running_webhook_url is not None:
            parsed = urlsplit(self.running_webhook_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError("HEALTH_API_RUNNING_WEBHOOK_URL must be an HTTP(S) URL")
            if parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError(
                    "HEALTH_API_RUNNING_WEBHOOK_URL cannot contain credentials, a query, "
                    "or a fragment"
                )
            if parsed.path != "/internal/webhooks/workouts-updated":
                raise ValueError(
                    "HEALTH_API_RUNNING_WEBHOOK_URL must use "
                    "/internal/webhooks/workouts-updated"
                )
            if parsed.scheme != "https" and not self.running_webhook_allow_http:
                raise ValueError(
                    "HTTP webhooks require HEALTH_API_RUNNING_WEBHOOK_ALLOW_HTTP=true "
                    "on a trusted private network"
                )
            if self.running_webhook_secret is None or len(
                self.running_webhook_secret.encode("utf-8")
            ) < 32:
                raise ValueError(
                    "HEALTH_API_RUNNING_WEBHOOK_SECRET must contain at least 32 bytes"
                )
        if self.running_webhook_timeout_seconds <= 0:
            raise ValueError("Webhook timeout must be greater than zero")
        if not 1 <= self.running_webhook_attempts <= 5:
            raise ValueError("Webhook attempts must be between 1 and 5")

    @classmethod
    def from_env(cls) -> ApiSettings:
        return cls(
            database_url=_required(ENV_DATABASE_URL),
            bearer_token=_required(ENV_TOKEN),
            sync_database_url=os.getenv(ENV_SYNC_DATABASE_URL) or None,
            sync_token=os.getenv(ENV_SYNC_TOKEN) or None,
            pool_min_size=_positive_int(ENV_POOL_MIN_SIZE, 1),
            pool_max_size=_positive_int(ENV_POOL_MAX_SIZE, 4),
            pool_timeout=_positive_int(ENV_POOL_TIMEOUT, 5),
            statement_timeout_ms=_positive_int(ENV_STATEMENT_TIMEOUT_MS, 15_000),
            weather_provider=os.getenv(ENV_WEATHER_PROVIDER, "open-meteo"),
            weather_enrichment_enabled=_boolean(ENV_WEATHER_ENRICHMENT_ENABLED),
            weather_timeout_seconds=_positive_float(ENV_WEATHER_TIMEOUT, 10.0),
            running_webhook_url=os.getenv(ENV_RUNNING_WEBHOOK_URL) or None,
            running_webhook_secret=os.getenv(ENV_RUNNING_WEBHOOK_SECRET) or None,
            running_webhook_allow_http=_boolean(ENV_RUNNING_WEBHOOK_ALLOW_HTTP),
            running_webhook_timeout_seconds=_positive_int(ENV_RUNNING_WEBHOOK_TIMEOUT, 3),
            running_webhook_attempts=_positive_int(ENV_RUNNING_WEBHOOK_ATTEMPTS, 3),
        )


__all__ = ["ApiSettings"]

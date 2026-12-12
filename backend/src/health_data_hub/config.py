from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_BATCH_SIZE = 5_000
DEFAULT_COMMIT_INTERVAL = 50_000
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_SQLITE_URL = "sqlite:///apple_health.db"
ENV_DATABASE_URL = "HEALTH_DATABASE_URL"
DEFAULT_IMPORT_ROOT = Path("healthhub-imports")
ENV_IMPORT_ROOT = "IMPORT_ROOT"
DEFAULT_WEATHER_PROVIDER = "open-meteo"
DEFAULT_WEATHER_TIMEOUT_SECONDS = 10.0
ENV_WEATHER_ENRICHMENT_ENABLED = "WEATHER_ENRICHMENT_ENABLED"
ENV_WEATHER_PROVIDER = "WEATHER_PROVIDER"
ENV_WEATHER_TIMEOUT_SECONDS = "WEATHER_TIMEOUT_SECONDS"


def _environment_integer(name: str, default: int) -> int:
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


@dataclass(slots=True, frozen=True)
class WeatherConfig:
    """Configuration shared by automatic enrichment and the backfill CLI."""

    enabled: bool = False
    provider: str = DEFAULT_WEATHER_PROVIDER
    timeout_seconds: float = DEFAULT_WEATHER_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        normalized_provider = self.provider.strip()
        if not normalized_provider:
            raise ValueError(f"{ENV_WEATHER_PROVIDER} cannot be empty")
        object.__setattr__(self, "provider", normalized_provider)
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError(f"{ENV_WEATHER_TIMEOUT_SECONDS} must be greater than zero")

    @classmethod
    def from_env(cls) -> WeatherConfig:
        return cls(
            enabled=_environment_boolean(ENV_WEATHER_ENRICHMENT_ENABLED, False),
            provider=os.getenv(ENV_WEATHER_PROVIDER, DEFAULT_WEATHER_PROVIDER),
            timeout_seconds=_environment_positive_float(
                ENV_WEATHER_TIMEOUT_SECONDS,
                DEFAULT_WEATHER_TIMEOUT_SECONDS,
            ),
        )


@dataclass(slots=True)
class ImportConfig:
    """Runtime configuration for the Apple Health importer."""

    database_url: str = DEFAULT_SQLITE_URL
    batch_size: int = DEFAULT_BATCH_SIZE
    commit_interval: int = DEFAULT_COMMIT_INTERVAL
    parse_routes: bool = False
    log_level: str = DEFAULT_LOG_LEVEL
    append: bool = False
    overwrite: bool = False

    @classmethod
    def from_env(cls) -> ImportConfig:
        return cls(database_url=os.getenv(ENV_DATABASE_URL, DEFAULT_SQLITE_URL))


@dataclass(slots=True)
class IngestConfig:
    """Runtime configuration for ZIP ingestion and lifecycle management."""

    database_url: str = DEFAULT_SQLITE_URL
    import_root: Path = DEFAULT_IMPORT_ROOT
    batch_size: int = DEFAULT_BATCH_SIZE
    commit_interval: int = DEFAULT_COMMIT_INTERVAL
    parse_routes: bool = True
    log_level: str = DEFAULT_LOG_LEVEL
    weather_enrichment_enabled: bool = False
    weather_provider: str = DEFAULT_WEATHER_PROVIDER
    weather_timeout_seconds: float = DEFAULT_WEATHER_TIMEOUT_SECONDS

    @classmethod
    def from_env(cls) -> IngestConfig:
        weather = WeatherConfig.from_env()
        return cls(
            database_url=os.getenv(ENV_DATABASE_URL, DEFAULT_SQLITE_URL),
            import_root=Path(os.getenv(ENV_IMPORT_ROOT, str(DEFAULT_IMPORT_ROOT))),
            batch_size=_environment_integer("IMPORT_BATCH_SIZE", DEFAULT_BATCH_SIZE),
            commit_interval=_environment_integer(
                "IMPORT_COMMIT_INTERVAL",
                DEFAULT_COMMIT_INTERVAL,
            ),
            parse_routes=_environment_boolean("IMPORT_PARSE_ROUTES", True),
            log_level=os.getenv("IMPORT_LOG_LEVEL", DEFAULT_LOG_LEVEL),
            weather_enrichment_enabled=weather.enabled,
            weather_provider=weather.provider,
            weather_timeout_seconds=weather.timeout_seconds,
        )


def resolve_database_url(explicit_url: str | None) -> str:
    """Resolve the effective database URL from CLI input or the environment."""

    return explicit_url or os.getenv(ENV_DATABASE_URL) or DEFAULT_SQLITE_URL

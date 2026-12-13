"""Generate credentials on a fresh Linux test host. Never copy production secrets."""

import argparse
import json
import os
import re
import secrets
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_TITLE = "Running Stats"


def dashboard_title(value):
    if not value.isprintable() or len(value.strip()) > 100:
        raise ValueError("Use a single dashboard title of up to 100 printable characters")
    return value.strip() or DEFAULT_TITLE


def write_private(path, contents, uid=0):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o400)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(contents)
    os.chown(path, uid, uid)


def configure(root, timezone, release, *, title=DEFAULT_TITLE, weather=False):
    title = dashboard_title(title)
    if os.geteuid() != 0:
        raise ValueError("Run this configuration step with sudo on the Linux test host")
    root = root.resolve()
    if not root.is_mount():
        raise ValueError("Data root must be a mounted filesystem")
    if not re.fullmatch(r"/[A-Za-z0-9_/-]+", str(root)):
        raise ValueError("Data root may contain letters, digits, underscores, hyphens and slashes")
    ZoneInfo(timezone)
    config = root / "config"
    if config.exists() or (release / ".env").exists():
        raise ValueError("Configuration exists; refusing to replace credentials")
    directories = ["postgresql-live", "reports", "analytics-state", "imports"]
    for name in directories:
        path = root / name
        if path.is_symlink() or (path.exists() and any(path.iterdir())):
            raise ValueError(f"Fresh installation requires an empty directory: {name}")
    config.mkdir(mode=0o700)
    for name in directories:
        path = root / name
        path.mkdir(mode=0o700, exist_ok=True)
        if name != "postgresql-live":
            os.chown(path, 10001, 10001)
            path.chmod(0o700)
    write_settings(root, timezone, release, title, weather)


def write_settings(root, timezone, release, title, weather):
    config = root / "config"
    passwords = {
        role: secrets.token_hex(32)
        for role in ("postgres", "healthhub_api", "healthhub_sync", "healthhub_ingest")
    }
    read_token, sync_token, webhook_secret = (secrets.token_hex(32) for _ in range(3))

    def dsn(role):
        return f"postgresql://{role}:{passwords[role]}@db:5432/healthhub"

    # postgres:16-bookworm re-executes its entrypoint as UID 999 before initdb.
    write_private(config / "postgres-password", passwords["postgres"] + "\n", uid=999)
    write_private(
        config / "init.json", json.dumps({"dsn": dsn("postgres"), "passwords": passwords})
    )
    api = {
        "HEALTH_API_DATABASE_URL": dsn("healthhub_api"),
        "HEALTH_API_TOKEN": read_token,
        "HEALTH_API_SYNC_DATABASE_URL": dsn("healthhub_sync"),
        "HEALTH_API_SYNC_TOKEN": sync_token,
        "HEALTH_API_WEATHER_ENRICHMENT_ENABLED": "false",
        "HEALTH_API_RUNNING_WEBHOOK_URL": "http://webhook:8091/internal/webhooks/workouts-updated",
        "HEALTH_API_RUNNING_WEBHOOK_SECRET": webhook_secret,
        # Development-only network, no published webhook port or production TLS bypass.
        "HEALTH_API_RUNNING_WEBHOOK_ALLOW_HTTP": "true",
    }
    analytics = {
        "HEALTH_API_URL": "http://api:8000",
        "HEALTH_API_TOKEN": read_token,
        "HEALTH_API_TLS_VERIFY": "true",
        "RUNNING_WEBHOOK_SECRET": webhook_secret,
        "RUN_REPORT_TITLE": title,
    }
    ingest = {
        "HEALTH_DATABASE_URL": dsn("healthhub_ingest"),
        "IMPORT_ROOT": "/imports",
        "WEATHER_ENRICHMENT_ENABLED": "true" if weather else "false",
    }
    for name, data in (("api", api), ("analytics", analytics), ("ingest", ingest)):
        write_private(config / f"{name}.json", json.dumps(data), uid=10001)
    write_private(
        release / ".env",
        f"DATA_ROOT={root}\nCONFIG_ROOT={config}\nREPORT_TIMEZONE={timezone}\n"
        f"WEATHER_NETWORK_INTERNAL={'false' if weather else 'true'}\n",
    )
    print("Test configuration created. Secrets remain on this server and were not printed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-only", required=True, action="store_true")
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--timezone", default="UTC")
    args = parser.parse_args()
    try:
        configure(args.data_root, args.timezone, Path(__file__).resolve().parent)
    except ValueError as error:
        parser.error(str(error))

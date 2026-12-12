"""Environment-file and TLS configuration helpers."""

from __future__ import annotations

import os
import re
from pathlib import Path

from .models import ReportError

def load_env_file(path: Path) -> None:
    """Load simple KEY=VALUE entries without overriding process variables."""
    if not path.exists():
        return

    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8-sig").splitlines(), start=1
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ReportError(f"Invalid .env entry on line {line_number}.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ.setdefault(key, value)


def parse_boolean_setting(value: str, name: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ReportError(f"{name} must be true or false, not {value!r}.")


def resolve_tls_verify(verify_tls: bool, ca_bundle: Path | None) -> bool | str:
    """Return the Requests ``verify`` value after validating an override path."""
    if not verify_tls:
        return False
    if ca_bundle is None:
        return True

    resolved_bundle = ca_bundle.expanduser().resolve()
    if not resolved_bundle.is_file():
        raise ReportError(f"HEALTH_API_CA_BUNDLE does not exist: {resolved_bundle}")
    return str(resolved_bundle)

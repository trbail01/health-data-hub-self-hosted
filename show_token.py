"""Display one generated API token to the server administrator."""

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKENS = {
    "read": ("Read-only bearer token", "HEALTH_API_TOKEN"),
    "sync": ("Workout sync bearer token", "HEALTH_API_SYNC_TOKEN"),
}


def read_token(kind, config=None):
    if config is None:
        from install_rocky import data_path

        state = json.loads((HERE / "installer-state.json").read_text())
        root = data_path(state["data_root"])
        if not root.is_mount():
            raise ValueError("Data mount unavailable")
        path = root / "config" / "api.json"
    else:
        path = Path(config).absolute()
    if path.resolve() != path or path.stat().st_mode & 0o077:
        raise ValueError("Unexpected API configuration permissions or path")
    return select_token(json.loads(path.read_text()), kind)


def select_token(settings, kind):
    token = settings[TOKENS[kind][1]]
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise ValueError("Unexpected generated token format")
    return token


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=TOKENS)
    parser.add_argument("--config", type=Path,
                        help="Protected API JSON path, e.g. /run/runtime.json inside Docker")
    args = parser.parse_args()
    if args.config is None and (not hasattr(os, "geteuid") or os.geteuid() != 0):
        parser.error("Use sudo for Rocky installer discovery, or --config as the configuration owner inside Docker")
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("Use an interactive terminal without redirection")
    label = TOKENS[args.kind][0]
    try:
        if input(f"Show {label} in terminal scrollback? [y/N] ").strip().lower() not in ("y", "yes"):
            return
        token = read_token(args.kind, config=args.config) if args.config else read_token(args.kind)
    except (EOFError, OSError, ValueError, KeyError, TypeError):
        parser.error("Cannot read the installed token. For Docker use --config /run/runtime.json inside the API container; for Rocky check the data mount and installer state.")
    print(f"{label}:\n{token}")


if __name__ == "__main__":
    main()

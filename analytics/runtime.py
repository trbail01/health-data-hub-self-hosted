"""Load a mounted per-service environment without putting secrets in image metadata."""

import json
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    settings = json.loads(Path("/run/runtime.json").read_text())
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in settings.items()):
        raise SystemExit("Runtime configuration must contain string values")
    os.environ.update(settings)
    os.execvp(sys.argv[1], sys.argv[1:])

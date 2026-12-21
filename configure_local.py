"""Fresh local setup, executed as root inside the backend container only."""

import os
import shutil
from pathlib import Path

from configure_test import configure


def main():
    root = Path("/data")
    release = root / "setup"
    release.mkdir(exist_ok=True)
    configure(root, "America/Chicago", release, title="Running Stats", weather=False)
    # Separate mounts preserve the existing per-service credential boundary.
    configs = [
        ("postgres-password", "db-config", "postgres-password", 999),
        ("init.json", "init-config", "init.json", 0),
        ("api.json", "api-config", "runtime.json", 10001),
        ("analytics.json", "analytics-config", "runtime.json", 10001),
        ("ingest.json", "ingest-config", "runtime.json", 10001),
    ]
    for source, directory, filename, uid in configs:
        folder = root / directory
        folder.mkdir(mode=0o700)
        os.chown(folder, uid, uid)
        target = folder / filename
        shutil.copy2(root / "config" / source, target)
        os.chown(target, uid, uid)
        target.chmod(0o400)
    print("Local storage and per-service credentials are ready.")


if __name__ == "__main__":
    main()

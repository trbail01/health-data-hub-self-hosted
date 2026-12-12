"""Hourly fallback using the same lock/state as webhook refreshes."""
import subprocess
import sys
import time

COMMAND = [
    sys.executable, "-m", "running_report.refresh",
    "--state-db", "/state/state.sqlite3", "--lock-file", "/state/generation.lock",
    "--published-file", "/reports/index.html", "--published-mode", "0640",
    "--", sys.executable, "generate_running_report.py", "--output", "/reports/index.html",
]

if __name__ == "__main__":
    while True:
        result = subprocess.run(COMMAND, check=False)
        time.sleep(3600 if result.returncode == 0 else 60)

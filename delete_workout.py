"""Interactively delete one workout from the local Docker deployment."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def deletion_sql(value):
    if not re.fullmatch(r"[0-9]{1,19}", value) or not 0 < int(value) <= 9223372036854775807:
        raise ValueError("Workout ID must be a positive PostgreSQL bigint.")
    workout_id = int(value)
    return f"""BEGIN;
DO $$
BEGIN
    PERFORM id FROM workouts WHERE id = {workout_id} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Workout ID does not exist; nothing deleted';
    END IF;
END $$;
DELETE FROM route_points WHERE workout_route_id IN
    (SELECT id FROM workout_routes WHERE workout_id = {workout_id});
DELETE FROM workout_routes WHERE workout_id = {workout_id};
DELETE FROM workout_statistics WHERE workout_id = {workout_id};
DELETE FROM workout_events WHERE workout_id = {workout_id};
DELETE FROM workout_activities WHERE workout_id = {workout_id};
DELETE FROM workout_weather WHERE workout_id = {workout_id};
DELETE FROM workouts WHERE id = {workout_id} RETURNING id;
COMMIT;
"""


def main():
    if not sys.stdin.isatty():
        print("Run this helper in an interactive terminal.", file=sys.stderr)
        return 1
    try:
        value = input("Workout ID to permanently delete: ").strip()
        sql = deletion_sql(value)
        workout_id = int(value)
        print("Target: compose.local.yaml / db / healthhub in the current Docker context.")
        print("This permanently removes the workout and its statistics, events, activities, routes and weather.")
        print("A later import or sync may recreate it. Back up first if you need recovery.")
        if input(f"Type DELETE {workout_id} to confirm: ").strip() != f"DELETE {workout_id}":
            print("Cancelled; nothing deleted.")
            return 0
        subprocess.run(
            ["docker", "compose", "-f", str(ROOT / "compose.local.yaml"),
             "exec", "-T", "db", "psql", "-X", "-U", "postgres", "-d", "healthhub",
             "-v", "ON_ERROR_STOP=1"],
            input=sql, text=True, check=True, cwd=ROOT,
        )
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.")
        return 1
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except subprocess.CalledProcessError:
        print("Deletion did not complete successfully. Review the database error above; do not assume it was deleted.", file=sys.stderr)
        return 1
    print(f"Deleted workout {workout_id}.")
    print("Refresh reports: docker compose -f compose.local.yaml restart reports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Validate test deployment auth and real PostgreSQL grants without retaining samples."""

import json
import os
import urllib.error
import urllib.request
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from health_data_hub.api.models import WorkoutSyncBatch
from health_data_hub.api.routers.sync import sync_workout_batch


def request(path, token=None, body=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(
        "http://127.0.0.1:8000" + path,
        headers=headers,
        data=None if body is None else json.dumps(body).encode(),
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, None


def main():
    read_token = os.environ["HEALTH_API_TOKEN"]
    sync_token = os.environ["HEALTH_API_SYNC_TOKEN"]
    assert request("/health")[0] == 200
    assert request("/v1/workouts/running")[0] == 401
    assert request("/v1/workouts/running", read_token)[0] == 200
    assert request("/v1/workouts/running", sync_token)[0] == 401
    assert request("/v1/sync/workouts", read_token, {})[0] == 401
    assert request("/v1/sync/workouts", sync_token, {})[0] == 422
    with psycopg.connect(os.environ["HEALTH_API_DATABASE_URL"]) as conn:
        assert not conn.execute(
            "SELECT has_table_privilege(current_user, 'workouts', 'INSERT')"
        ).fetchone()[0]
        assert not conn.execute(
            "SELECT has_schema_privilege(current_user, 'public', 'CREATE')"
        ).fetchone()[0]
    batch = WorkoutSyncBatch.model_validate(
        {
            "batch_id": str(uuid4()),
            "device_id": str(uuid4()),
            "workouts": [
                {
                    "healthkit_uuid": str(uuid4()),
                    "activity_type": "running",
                    "start_date": "2020-01-01T12:00:00Z",
                    "end_date": "2020-01-01T12:10:00Z",
                    "duration_seconds": 600,
                    "source": {"name": "Synthetic deployment check"},
                    "device": {},
                    "metadata": {},
                    "statistics": [{"type": "distance_walking_running", "sum": 2000, "unit": "m"}],
                }
            ],
        }
    )
    with psycopg.connect(
        os.environ["HEALTH_API_SYNC_DATABASE_URL"], autocommit=True, row_factory=dict_row
    ) as conn:
        with conn.transaction(force_rollback=True):
            assert sync_workout_batch(conn, batch).inserted == 1
            assert sync_workout_batch(conn, batch).inserted == 1
            count = conn.execute(
                "SELECT count(*) AS n FROM workouts WHERE healthkit_uuid = %s",
                (str(batch.workouts[0].healthkit_uuid),),
            ).fetchone()["n"]
            assert count == 1
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM imports WHERE client_batch_id = %s",
                (str(batch.batch_id),),
            ).fetchone()["n"]
            == 0
        )
    print(
        "PASS: health, authentication, validation, read-role restrictions, sync SQL grants, retry deduplication, and rollback."
    )


if __name__ == "__main__":
    main()

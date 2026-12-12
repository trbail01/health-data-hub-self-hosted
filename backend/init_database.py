"""Explicit fresh-install bootstrap. Never run automatically from the API."""

import hashlib
import json
from importlib.resources import files
from pathlib import Path

import psycopg
from psycopg import sql


def initialize(config):
    schema = files("health_data_hub.database.schema").joinpath("postgres.sql").read_text()
    digest = hashlib.sha256(schema.encode()).hexdigest()
    with psycopg.connect(config["dsn"]) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(4736072, 1)")
        if conn.execute("SELECT to_regclass('deployment.bootstrap')").fetchone()[0]:
            stored = conn.execute("SELECT schema_hash FROM deployment.bootstrap").fetchone()
            if stored != (digest,):
                raise RuntimeError("Schema differs; a reviewed upgrade is required")
            print("This schema is already initialized; no changes made.")
            return
        if conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'").fetchone()[0]:
            raise RuntimeError("Refusing to bootstrap an existing database")
        conn.execute("CREATE ROLE healthhub_owner NOLOGIN")
        for role in ("healthhub_api", "healthhub_sync", "healthhub_ingest"):
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(config["passwords"][role])
                )
            )
        conn.execute("REVOKE ALL ON DATABASE healthhub FROM PUBLIC")
        conn.execute(
            "GRANT CONNECT ON DATABASE healthhub TO healthhub_api, healthhub_sync, healthhub_ingest"
        )
        conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        conn.execute("GRANT USAGE, CREATE ON SCHEMA public TO healthhub_owner")
        conn.execute("SET LOCAL ROLE healthhub_owner")
        conn.execute(schema)
        conn.execute("RESET ROLE")
        conn.execute(
            "GRANT USAGE ON SCHEMA public TO healthhub_api, healthhub_sync, healthhub_ingest"
        )
        conn.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO healthhub_api")
        conn.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO healthhub_ingest"
        )
        conn.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO healthhub_ingest")
        # Match the authoritative sync grants from migrations 004, 005, and 007.
        conn.execute(
            "GRANT SELECT, INSERT, UPDATE ON imports, workouts, workout_routes, route_points TO healthhub_sync"
        )
        conn.execute(
            "GRANT SELECT, INSERT, DELETE ON workout_statistics, healthkit_workout_tombstones TO healthhub_sync"
        )
        conn.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON workout_weather TO healthhub_sync")
        conn.execute(
            "GRANT USAGE, SELECT ON SEQUENCE imports_id_seq, workouts_id_seq, workout_statistics_id_seq, workout_routes_id_seq, workout_weather_id_seq TO healthhub_sync"
        )
        conn.execute("CREATE SCHEMA deployment")
        conn.execute("CREATE TABLE deployment.bootstrap (schema_hash text NOT NULL)")
        conn.execute("INSERT INTO deployment.bootstrap VALUES (%s)", (digest,))
    print("Fresh database initialized with separate read, sync, and ingestion roles.")


if __name__ == "__main__":
    try:
        initialize(json.loads(Path("/run/init.json").read_text()))
    except (psycopg.Error, OSError, ValueError, RuntimeError, KeyError) as error:
        # SQL exceptions can embed credentials; report only their type.
        raise SystemExit(
            f"Database initialization failed ({type(error).__name__}); inspect configuration and database state."
        ) from None

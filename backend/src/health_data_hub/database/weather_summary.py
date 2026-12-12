"""Atomic SQL selection of precipitation evidence during weather upserts."""


def summary_update_sql(backend: str) -> str:
    """Retain better precipitation for the same duration and location, even on force.

    Prefer coverage, then finer resolution, then historical status. Temperature
    and wind can refresh independently. SQL runs inside the ON CONFLICT update
    so concurrent writers cannot silently downgrade retained evidence.
    """
    old = "workout_weather.workout_summary_json"
    new = "excluded.workout_summary_json"

    def field(obj: str, path: str) -> str:
        if backend == "postgres":
            return f"({obj} #>> '{{{path.replace('.', ',')}}}')"
        return f"json_extract({obj}, '$.{path}')"

    same_basis = "\n AND ".join(
        f"{field(old, key)} = {field(new, key)}"
        for key in ("start_ts", "end_ts", "latitude", "longitude")
    )
    merged = new
    # Keep the selected result and native evidence independently. A full hourly
    # summary may be preferable to a partial HRRR total, but must not erase it.
    for component in ("precipitation", "hrrr_precipitation"):
        old_coverage = f"CAST({field(old, component + '.covered_seconds')} AS BIGINT)"
        new_coverage = f"COALESCE(CAST({field(new, component + '.covered_seconds')} AS BIGINT), 0)"
        old_resolution = f"CAST({field(old, component + '.resolution_seconds')} AS BIGINT)"
        new_resolution = (
            f"COALESCE(CAST({field(new, component + '.resolution_seconds')} AS BIGINT), 3600)"
        )
        old_native = f"COALESCE(CAST({field(old, component + '.native_resolution_seconds')} AS BIGINT), 3600)"
        new_native = f"COALESCE(CAST({field(new, component + '.native_resolution_seconds')} AS BIGINT), 3600)"
        if backend == "postgres":
            keep = f"jsonb_set(({merged}), '{{{component}}}', {old} -> '{component}')"
            old_historical = f"{field(old, component + '.provisional')} = 'false'"
            new_provisional = f"{field(new, component + '.provisional')} = 'true'"
        else:
            keep = f"json_set(({merged}), '$.{component}', json_extract({old}, '$.{component}'))"
            old_historical = f"{field(old, component + '.provisional')} = 0"
            new_provisional = f"{field(new, component + '.provisional')} = 1"
        merged = f"""CASE WHEN {same_basis}
             AND ({old_coverage} > {new_coverage}
                  OR ({old_coverage} = {new_coverage}
                      AND ({old_resolution} < {new_resolution}
                           OR ({old_resolution} = {new_resolution}
                               AND ({old_native} < {new_native}
                                    OR ({old_native} = {new_native}
                                        AND {old_historical} AND {new_provisional}))))))
            THEN {keep}
            ELSE ({merged})
        END"""
    empty = f"{new} = '{{}}'::jsonb" if backend == "postgres" else f"{new} = '{{}}'"
    return f"""CASE
        WHEN {empty}
         AND workout_weather.latitude = excluded.latitude
         AND workout_weather.longitude = excluded.longitude
         AND workout_weather.weather_ts = excluded.weather_ts
        THEN {old}
        ELSE ({merged})
    END"""

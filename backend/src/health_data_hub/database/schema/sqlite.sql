PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA temp_store = MEMORY;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY,
    source_path TEXT NOT NULL,
    source_size INTEGER,
    filename TEXT,
    file_sha256 TEXT,
    parser_version TEXT,
    imported_at TEXT NOT NULL,
    completed_at TEXT,
    export_date TEXT,
    status TEXT NOT NULL,
    counts_json TEXT,
    error_text TEXT,
    stored_path TEXT
);

CREATE TABLE IF NOT EXISTS export_metadata (
    import_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value TEXT,
    PRIMARY KEY (import_id, key),
    FOREIGN KEY (import_id) REFERENCES imports(id)
);

CREATE TABLE IF NOT EXISTS record_types (
    id INTEGER PRIMARY KEY,
    identifier TEXT NOT NULL UNIQUE,
    short_name TEXT NOT NULL,
    kind TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    UNIQUE (name, version)
);

CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY,
    raw_device TEXT NOT NULL UNIQUE,
    name TEXT,
    manufacturer TEXT,
    model TEXT,
    hardware TEXT,
    software TEXT,
    local_identifier TEXT,
    udi_device_identifier TEXT
);

CREATE TABLE IF NOT EXISTS correlations (
    id INTEGER PRIMARY KEY,
    correlation_hash TEXT NOT NULL UNIQUE,
    import_id INTEGER NOT NULL,
    type TEXT,
    type_short TEXT,
    source_name TEXT,
    source_version TEXT,
    device TEXT,
    creation_date TEXT,
    start_date TEXT,
    end_date TEXT,
    creation_ts INTEGER,
    start_ts INTEGER,
    end_ts INTEGER,
    local_date TEXT,
    timezone_offset_minutes INTEGER,
    metadata_json TEXT,
    extras_json TEXT,
    FOREIGN KEY (import_id) REFERENCES imports(id)
);

CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY,
    record_hash TEXT NOT NULL UNIQUE,
    import_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    source_id INTEGER,
    device_id INTEGER,
    unit TEXT,
    creation_date TEXT,
    start_date TEXT,
    end_date TEXT,
    creation_ts INTEGER,
    start_ts INTEGER,
    end_ts INTEGER,
    local_date TEXT,
    timezone_offset_minutes INTEGER,
    value TEXT,
    value_numeric REAL,
    value_short TEXT,
    metadata_json TEXT,
    extras_json TEXT,
    correlation_id INTEGER,
    FOREIGN KEY (import_id) REFERENCES imports(id),
    FOREIGN KEY (type_id) REFERENCES record_types(id),
    FOREIGN KEY (source_id) REFERENCES sources(id),
    FOREIGN KEY (device_id) REFERENCES devices(id),
    FOREIGN KEY (correlation_id) REFERENCES correlations(id)
);

CREATE TABLE IF NOT EXISTS record_metadata (
    record_hash TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT,
    value_numeric REAL,
    PRIMARY KEY (record_hash, key),
    FOREIGN KEY (record_hash) REFERENCES records(record_hash)
);

CREATE TABLE IF NOT EXISTS workouts (
    id INTEGER PRIMARY KEY,
    workout_hash TEXT NOT NULL UNIQUE,
    import_id INTEGER NOT NULL,
    activity_type TEXT,
    activity_type_short TEXT,
    source_name TEXT,
    source_version TEXT,
    device TEXT,
    creation_date TEXT,
    start_date TEXT,
    end_date TEXT,
    creation_ts INTEGER,
    start_ts INTEGER,
    end_ts INTEGER,
    local_date TEXT,
    timezone_offset_minutes INTEGER,
    duration REAL,
    duration_unit TEXT,
    total_distance REAL,
    total_distance_unit TEXT,
    total_energy_burned REAL,
    total_energy_burned_unit TEXT,
    metadata_json TEXT,
    extras_json TEXT,
    FOREIGN KEY (import_id) REFERENCES imports(id)
);

CREATE TABLE IF NOT EXISTS workout_statistics (
    id INTEGER PRIMARY KEY,
    statistic_hash TEXT NOT NULL UNIQUE,
    workout_id INTEGER NOT NULL,
    type TEXT,
    type_short TEXT,
    start_date TEXT,
    end_date TEXT,
    start_ts INTEGER,
    end_ts INTEGER,
    average REAL,
    minimum REAL,
    maximum REAL,
    sum REAL,
    most_recent REAL,
    unit TEXT,
    extras_json TEXT,
    FOREIGN KEY (workout_id) REFERENCES workouts(id)
);

CREATE TABLE IF NOT EXISTS workout_events (
    id INTEGER PRIMARY KEY,
    event_hash TEXT NOT NULL UNIQUE,
    workout_id INTEGER NOT NULL,
    type TEXT,
    type_short TEXT,
    event_date TEXT,
    event_ts INTEGER,
    duration REAL,
    duration_unit TEXT,
    metadata_json TEXT,
    extras_json TEXT,
    FOREIGN KEY (workout_id) REFERENCES workouts(id)
);

CREATE TABLE IF NOT EXISTS workout_routes (
    id INTEGER PRIMARY KEY,
    route_hash TEXT NOT NULL UNIQUE,
    workout_id INTEGER NOT NULL,
    source_name TEXT,
    source_version TEXT,
    creation_date TEXT,
    start_date TEXT,
    end_date TEXT,
    creation_ts INTEGER,
    start_ts INTEGER,
    end_ts INTEGER,
    file_path TEXT,
    metadata_json TEXT,
    extras_json TEXT,
    FOREIGN KEY (workout_id) REFERENCES workouts(id)
);

CREATE TABLE IF NOT EXISTS workout_activities (
    id INTEGER PRIMARY KEY,
    activity_hash TEXT NOT NULL UNIQUE,
    workout_id INTEGER NOT NULL,
    activity_type TEXT,
    activity_type_short TEXT,
    start_date TEXT,
    end_date TEXT,
    start_ts INTEGER,
    end_ts INTEGER,
    duration REAL,
    duration_unit TEXT,
    total_distance REAL,
    total_distance_unit TEXT,
    total_energy_burned REAL,
    total_energy_burned_unit TEXT,
    metadata_json TEXT,
    extras_json TEXT,
    FOREIGN KEY (workout_id) REFERENCES workouts(id)
);

CREATE TABLE IF NOT EXISTS route_points (
    workout_route_id INTEGER NOT NULL,
    sequence INTEGER NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    elevation REAL,
    recorded_at TEXT,
    recorded_ts INTEGER,
    extensions_json TEXT,
    PRIMARY KEY (workout_route_id, sequence),
    FOREIGN KEY (workout_route_id) REFERENCES workout_routes(id)
);

CREATE TABLE IF NOT EXISTS workout_weather (
    id INTEGER PRIMARY KEY,
    workout_id INTEGER NOT NULL,
    provider TEXT NOT NULL CHECK (length(trim(provider)) > 0),
    weather_timestamp TEXT NOT NULL,
    weather_ts INTEGER NOT NULL,
    latitude REAL NOT NULL CHECK (latitude BETWEEN -90.0 AND 90.0),
    longitude REAL NOT NULL CHECK (longitude BETWEEN -180.0 AND 180.0),
    temperature REAL,
    temperature_unit TEXT,
    apparent_temperature REAL,
    apparent_temperature_unit TEXT,
    humidity REAL,
    humidity_unit TEXT,
    wind_speed REAL,
    wind_speed_unit TEXT,
    wind_direction REAL,
    wind_direction_unit TEXT,
    wind_gusts REAL,
    wind_gusts_unit TEXT,
    precipitation REAL,
    precipitation_unit TEXT,
    weather_code INTEGER,
    provider_metadata_json TEXT NOT NULL DEFAULT '{}',
    workout_summary_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (workout_id, provider),
    FOREIGN KEY (workout_id) REFERENCES workouts(id)
);

CREATE TABLE IF NOT EXISTS activity_summaries (
    id INTEGER PRIMARY KEY,
    summary_hash TEXT NOT NULL UNIQUE,
    import_id INTEGER NOT NULL,
    date_components TEXT NOT NULL,
    active_energy_burned REAL,
    active_energy_burned_goal REAL,
    active_energy_burned_unit TEXT,
    apple_exercise_time REAL,
    apple_exercise_time_goal REAL,
    apple_stand_hours REAL,
    apple_stand_hours_goal REAL,
    extras_json TEXT,
    FOREIGN KEY (import_id) REFERENCES imports(id)
);

CREATE TABLE IF NOT EXISTS clinical_records (
    id INTEGER PRIMARY KEY,
    clinical_hash TEXT NOT NULL UNIQUE,
    import_id INTEGER NOT NULL,
    type TEXT,
    type_short TEXT,
    identifier TEXT,
    source_name TEXT,
    source_url TEXT,
    fhir_version TEXT,
    received_date TEXT,
    received_ts INTEGER,
    resource_file_path TEXT,
    attributes_json TEXT,
    FOREIGN KEY (import_id) REFERENCES imports(id)
);

CREATE TABLE IF NOT EXISTS unhandled_elements (
    id INTEGER PRIMARY KEY,
    element_hash TEXT NOT NULL UNIQUE,
    import_id INTEGER NOT NULL,
    tag TEXT NOT NULL,
    attributes_json TEXT,
    child_tags_json TEXT,
    FOREIGN KEY (import_id) REFERENCES imports(id)
);

CREATE INDEX IF NOT EXISTS idx_records_type_start ON records(type_id, start_ts);
CREATE INDEX IF NOT EXISTS idx_records_local_date ON records(local_date);
CREATE INDEX IF NOT EXISTS idx_records_source ON records(source_id);
CREATE INDEX IF NOT EXISTS idx_records_correlation ON records(correlation_id);
CREATE INDEX IF NOT EXISTS idx_record_metadata_key_value ON record_metadata(key, value);
CREATE INDEX IF NOT EXISTS idx_workouts_activity_start ON workouts(activity_type_short, start_ts);
CREATE INDEX IF NOT EXISTS idx_workouts_local_date ON workouts(local_date);
CREATE INDEX IF NOT EXISTS idx_workout_statistics_workout_type ON workout_statistics(workout_id, type_short);
CREATE INDEX IF NOT EXISTS idx_workout_routes_workout ON workout_routes(workout_id);
CREATE INDEX IF NOT EXISTS idx_route_points_time ON route_points(recorded_ts);
CREATE INDEX IF NOT EXISTS idx_workout_weather_provider_ts
ON workout_weather(provider, weather_ts);

DROP VIEW IF EXISTS health_records;
CREATE VIEW health_records AS
SELECT
    r.id,
    rt.identifier AS type,
    rt.short_name AS type_short,
    rt.kind AS record_kind,
    s.name AS source_name,
    NULLIF(s.version, '') AS source_version,
    d.raw_device AS device,
    d.name AS device_name,
    d.manufacturer AS device_manufacturer,
    d.model AS device_model,
    d.hardware AS device_hardware,
    d.software AS device_software,
    r.unit,
    r.creation_date,
    r.start_date,
    r.end_date,
    r.creation_ts,
    r.start_ts,
    r.end_ts,
    r.local_date,
    r.timezone_offset_minutes,
    r.value,
    r.value_numeric,
    r.value_short,
    r.metadata_json,
    r.extras_json,
    r.correlation_id,
    r.record_hash,
    r.import_id
FROM records AS r
JOIN record_types AS rt ON rt.id = r.type_id
LEFT JOIN sources AS s ON s.id = r.source_id
LEFT JOIN devices AS d ON d.id = r.device_id;

DROP VIEW IF EXISTS record_type_counts;
CREATE VIEW record_type_counts AS
SELECT
    rt.identifier AS type,
    rt.short_name AS type_short,
    rt.kind AS record_kind,
    COUNT(*) AS record_count,
    COUNT(DISTINCT r.local_date) AS days_recorded,
    MIN(r.start_date) AS first_record,
    MAX(r.start_date) AS latest_record
FROM records AS r
JOIN record_types AS rt ON rt.id = r.type_id
GROUP BY rt.id;

DROP VIEW IF EXISTS quantity_records;
CREATE VIEW quantity_records AS
SELECT * FROM health_records WHERE record_kind = 'quantity';

DROP VIEW IF EXISTS category_records;
CREATE VIEW category_records AS
SELECT * FROM health_records WHERE record_kind = 'category';

DROP VIEW IF EXISTS running_workout_summary;
CREATE VIEW running_workout_summary AS
WITH statistic_summary AS (
    SELECT
        ws.workout_id,
        MAX(CASE WHEN ws.type_short = 'distance_walking_running' THEN ws.sum END) AS distance,
        MAX(CASE WHEN ws.type_short = 'distance_walking_running' THEN ws.unit END)
            AS distance_unit,
        MAX(CASE WHEN ws.type_short = 'active_energy_burned' THEN ws.sum END)
            AS active_energy,
        MAX(CASE WHEN ws.type_short = 'active_energy_burned' THEN ws.unit END)
            AS active_energy_unit,
        MAX(CASE WHEN ws.type_short = 'heart_rate' THEN ws.average END)
            AS average_heart_rate,
        MAX(CASE WHEN ws.type_short = 'heart_rate' THEN ws.maximum END)
            AS maximum_heart_rate,
        MAX(CASE WHEN ws.type_short = 'running_speed' THEN ws.average END)
            AS average_running_speed,
        MAX(CASE WHEN ws.type_short = 'running_speed' THEN ws.unit END)
            AS running_speed_unit,
        MAX(CASE WHEN ws.type_short = 'running_power' THEN ws.average END)
            AS average_running_power,
        MAX(CASE WHEN ws.type_short = 'running_power' THEN ws.minimum END)
            AS minimum_running_power,
        MAX(CASE WHEN ws.type_short = 'running_power' THEN ws.maximum END)
            AS maximum_running_power,
        MAX(CASE WHEN ws.type_short = 'running_power' THEN ws.unit END)
            AS running_power_unit,
        MAX(CASE WHEN ws.type_short = 'running_stride_length' THEN ws.average END)
            AS average_stride_length,
        MAX(CASE WHEN ws.type_short = 'running_stride_length' THEN ws.unit END)
            AS stride_length_unit,
        MAX(CASE WHEN ws.type_short = 'running_ground_contact_time' THEN ws.average END)
            AS average_ground_contact_time,
        MAX(CASE WHEN ws.type_short = 'running_ground_contact_time' THEN ws.unit END)
            AS ground_contact_time_unit,
        MAX(CASE WHEN ws.type_short = 'running_vertical_oscillation' THEN ws.average END)
            AS average_vertical_oscillation,
        MAX(CASE WHEN ws.type_short = 'running_vertical_oscillation' THEN ws.unit END)
            AS vertical_oscillation_unit
    FROM workout_statistics AS ws
    GROUP BY ws.workout_id
),
raw_running_metrics AS (
    SELECT
        w.id AS workout_id,
        SUM(CASE WHEN rt.short_name = 'step_count' THEN r.value_numeric END) AS total_steps,
        AVG(CASE WHEN rt.short_name = 'running_speed' THEN r.value_numeric END)
            AS average_running_speed,
        MAX(CASE WHEN rt.short_name = 'running_speed' THEN r.unit END)
            AS running_speed_unit,
        AVG(CASE WHEN rt.short_name = 'running_stride_length' THEN r.value_numeric END)
            AS average_stride_length,
        MAX(CASE WHEN rt.short_name = 'running_stride_length' THEN r.unit END)
            AS stride_length_unit,
        AVG(CASE WHEN rt.short_name = 'running_ground_contact_time' THEN r.value_numeric END)
            AS average_ground_contact_time,
        MAX(CASE WHEN rt.short_name = 'running_ground_contact_time' THEN r.unit END)
            AS ground_contact_time_unit,
        AVG(CASE WHEN rt.short_name = 'running_vertical_oscillation' THEN r.value_numeric END)
            AS average_vertical_oscillation,
        MAX(CASE WHEN rt.short_name = 'running_vertical_oscillation' THEN r.unit END)
            AS vertical_oscillation_unit
    FROM workouts AS w
    JOIN records AS r
      ON r.value_numeric IS NOT NULL
     AND r.local_date BETWEEN date(w.local_date, '-1 day') AND date(w.local_date, '+1 day')
     AND r.start_ts < w.end_ts
     AND COALESCE(r.end_ts, r.start_ts) > w.start_ts
    JOIN record_types AS rt ON rt.id = r.type_id
    WHERE w.activity_type_short = 'running'
      AND w.start_ts IS NOT NULL
      AND w.end_ts IS NOT NULL
      AND rt.short_name IN (
          'step_count',
          'running_speed',
          'running_stride_length',
          'running_ground_contact_time',
          'running_vertical_oscillation'
      )
    GROUP BY w.id
)
SELECT
    w.id AS workout_id,
    w.start_date,
    w.local_date,
    w.duration,
    w.duration_unit,
    stats.distance,
    stats.distance_unit,
    stats.active_energy,
    stats.active_energy_unit,
    stats.average_heart_rate,
    stats.maximum_heart_rate,
    COALESCE(stats.average_running_speed, raw.average_running_speed)
        AS average_running_speed,
    CASE
        WHEN stats.average_running_speed IS NOT NULL THEN stats.running_speed_unit
        ELSE raw.running_speed_unit
    END AS running_speed_unit,
    stats.average_running_power,
    stats.minimum_running_power,
    stats.maximum_running_power,
    stats.running_power_unit,
    CASE
        WHEN raw.total_steps IS NULL OR w.duration IS NULL OR w.duration <= 0 THEN NULL
        WHEN LOWER(TRIM(w.duration_unit)) IN ('min', 'mins', 'minute', 'minutes')
            THEN raw.total_steps / w.duration
        WHEN LOWER(TRIM(w.duration_unit)) IN ('s', 'sec', 'secs', 'second', 'seconds')
            THEN raw.total_steps / (w.duration / 60.0)
        WHEN LOWER(TRIM(w.duration_unit)) IN ('h', 'hr', 'hrs', 'hour', 'hours')
            THEN raw.total_steps / (w.duration * 60.0)
        WHEN w.end_ts > w.start_ts THEN raw.total_steps / ((w.end_ts - w.start_ts) / 60.0)
        ELSE NULL
    END AS average_cadence,
    CASE
        WHEN raw.total_steps IS NOT NULL
         AND w.duration > 0
         AND (
             LOWER(TRIM(w.duration_unit)) IN (
                 'min', 'mins', 'minute', 'minutes',
                 's', 'sec', 'secs', 'second', 'seconds',
                 'h', 'hr', 'hrs', 'hour', 'hours'
             )
             OR w.end_ts > w.start_ts
         ) THEN 'steps/min'
        ELSE NULL
    END AS cadence_unit,
    COALESCE(stats.average_stride_length, raw.average_stride_length)
        AS average_stride_length,
    CASE
        WHEN stats.average_stride_length IS NOT NULL THEN stats.stride_length_unit
        ELSE raw.stride_length_unit
    END AS stride_length_unit,
    COALESCE(stats.average_ground_contact_time, raw.average_ground_contact_time)
        AS average_ground_contact_time,
    CASE
        WHEN stats.average_ground_contact_time IS NOT NULL THEN stats.ground_contact_time_unit
        ELSE raw.ground_contact_time_unit
    END AS ground_contact_time_unit,
    COALESCE(stats.average_vertical_oscillation, raw.average_vertical_oscillation)
        AS average_vertical_oscillation,
    CASE
        WHEN stats.average_vertical_oscillation IS NOT NULL THEN stats.vertical_oscillation_unit
        ELSE raw.vertical_oscillation_unit
    END AS vertical_oscillation_unit
FROM workouts AS w
LEFT JOIN statistic_summary AS stats ON stats.workout_id = w.id
LEFT JOIN raw_running_metrics AS raw ON raw.workout_id = w.id
WHERE w.activity_type_short = 'running';

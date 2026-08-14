PRAGMA foreign_keys = ON;

CREATE TABLE metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;

CREATE TABLE sources (
    source_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    authors_or_organization TEXT NOT NULL,
    publication_year INTEGER,
    url TEXT NOT NULL,
    citation TEXT NOT NULL,
    license TEXT,
    notes TEXT
) STRICT;

CREATE TABLE releases (
    release_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    title TEXT NOT NULL,
    download_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    media_type TEXT NOT NULL,
    notes TEXT
) STRICT;

CREATE TABLE models (
    model_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    name TEXT NOT NULL,
    population_scope TEXT NOT NULL,
    start_year INTEGER,
    methodology TEXT NOT NULL,
    notes TEXT
) STRICT;

CREATE TABLE locations (
    location_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    code TEXT,
    location_key TEXT NOT NULL UNIQUE,
    location_type TEXT NOT NULL CHECK (
        location_type IN ('world', 'country_or_area', 'aggregate', 'aggregate_or_historical')
    )
) STRICT;

CREATE TABLE metrics (
    metric_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    unit TEXT NOT NULL,
    description TEXT NOT NULL
) STRICT;

CREATE TABLE observations (
    observation_id INTEGER PRIMARY KEY,
    location_id INTEGER NOT NULL REFERENCES locations(location_id),
    metric_id TEXT NOT NULL REFERENCES metrics(metric_id),
    year INTEGER NOT NULL,
    value INTEGER NOT NULL CHECK (value >= 0),
    status TEXT NOT NULL CHECK (
        status IN ('reconstruction', 'historical_estimate', 'estimate', 'projection', 'model_checkpoint')
    ),
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    release_id TEXT REFERENCES releases(release_id),
    model_id TEXT REFERENCES models(model_id),
    is_interpolated INTEGER NOT NULL DEFAULT 0 CHECK (is_interpolated IN (0, 1)),
    notes TEXT
) STRICT;

CREATE UNIQUE INDEX observations_natural_key
ON observations(location_id, metric_id, year, ifnull(model_id, ''));

CREATE INDEX observations_lookup
ON observations(metric_id, location_id, year);

CREATE TABLE cumulative_birth_checkpoint_details (
    observation_id INTEGER PRIMARY KEY REFERENCES observations(observation_id) ON DELETE CASCADE,
    date_label TEXT NOT NULL,
    population_alive INTEGER CHECK (population_alive >= 0),
    births_in_prior_interval INTEGER CHECK (births_in_prior_interval >= 0),
    crude_birth_rate_low REAL CHECK (crude_birth_rate_low >= 0),
    crude_birth_rate_high REAL CHECK (crude_birth_rate_high >= 0),
    life_expectancy_years REAL CHECK (life_expectancy_years >= 0),
    source_status TEXT NOT NULL CHECK (
        source_status IN ('reconstruction', 'estimate', 'projection')
    ),
    CHECK (
        crude_birth_rate_low IS NULL OR crude_birth_rate_high IS NULL
        OR crude_birth_rate_low <= crude_birth_rate_high
    )
) STRICT;

CREATE TABLE function_fits (
    fit_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    model_id TEXT REFERENCES models(model_id),
    location_id INTEGER NOT NULL REFERENCES locations(location_id),
    quantity TEXT NOT NULL CHECK (
        quantity IN ('population', 'cumulative_births', 'cumulative_deaths')
    ),
    method TEXT NOT NULL CHECK (method = 'pchip'),
    start_year INTEGER NOT NULL,
    end_year INTEGER NOT NULL,
    input_point_count INTEGER NOT NULL CHECK (input_point_count >= 2),
    segment_count INTEGER NOT NULL CHECK (segment_count = input_point_count - 1),
    rmse REAL NOT NULL CHECK (rmse >= 0),
    max_abs_error REAL NOT NULL CHECK (max_abs_error >= 0),
    notes TEXT,
    CHECK (start_year < end_year)
) STRICT;

CREATE TABLE function_segments (
    fit_id TEXT NOT NULL REFERENCES function_fits(fit_id) ON DELETE CASCADE,
    segment_index INTEGER NOT NULL CHECK (segment_index >= 0),
    start_year INTEGER NOT NULL,
    end_year INTEGER NOT NULL,
    coefficient_a REAL NOT NULL,
    coefficient_b REAL NOT NULL,
    coefficient_c REAL NOT NULL,
    coefficient_d REAL NOT NULL,
    PRIMARY KEY (fit_id, segment_index),
    UNIQUE (fit_id, start_year),
    CHECK (start_year < end_year)
) STRICT;

CREATE INDEX function_fits_lookup
ON function_fits(quantity, model_id, location_id);

CREATE VIEW v_world_population AS
SELECT o.year, o.value AS population, o.status, o.source_id, o.is_interpolated
FROM observations o
JOIN locations l USING (location_id)
WHERE l.location_key = 'OWID_WRL'
  AND o.metric_id = 'population'
  AND o.model_id IS NULL;

CREATE VIEW v_world_births AS
SELECT o.year, o.value AS births, o.status, o.source_id
FROM observations o
JOIN locations l USING (location_id)
WHERE l.location_key = 'OWID_WRL'
  AND o.metric_id = 'births'
  AND o.model_id IS NULL;

CREATE VIEW v_world_demography AS
WITH years AS (
    SELECT year FROM v_world_population
    UNION
    SELECT year FROM v_world_births
)
SELECT
    years.year,
    p.population,
    p.status AS population_status,
    b.births,
    b.status AS births_status
FROM years
LEFT JOIN v_world_population p USING (year)
LEFT JOIN v_world_births b USING (year)
ORDER BY years.year;

CREATE VIEW v_cumulative_birth_models AS
SELECT
    m.model_id,
    m.name AS model_name,
    o.year,
    d.date_label,
    o.value AS cumulative_births,
    d.population_alive,
    CASE
        WHEN d.population_alive IS NOT NULL THEN o.value - d.population_alive
    END AS cumulative_deaths,
    CASE
        WHEN d.population_alive IS NOT NULL AND o.value > 0
        THEN 100.0 * (o.value - d.population_alive) / o.value
    END AS percent_dead,
    d.births_in_prior_interval,
    d.crude_birth_rate_low,
    d.crude_birth_rate_high,
    d.life_expectancy_years,
    d.source_status,
    o.notes
FROM observations o
JOIN models m USING (model_id)
JOIN cumulative_birth_checkpoint_details d USING (observation_id)
WHERE o.metric_id = 'cumulative_births'
ORDER BY m.model_id, o.year;

CREATE VIEW v_prb2022_un_approx_trajectory AS
WITH baseline AS (
    SELECT cumulative_births, population_alive
    FROM v_cumulative_birth_models
    WHERE model_id = 'prb_2022' AND year = 2022
),
births_2022 AS (
    SELECT births FROM v_world_births WHERE year = 2022
),
trajectory AS (
    SELECT
        2022 AS year,
        baseline.cumulative_births,
        NULL AS births,
        'baseline' AS births_status
    FROM baseline
    UNION ALL
    SELECT
        b.year,
        CAST(round(
            baseline.cumulative_births
            + 0.5 * births_2022.births
            + sum(b.births) OVER (ORDER BY b.year ROWS UNBOUNDED PRECEDING)
            - 0.5 * b.births
        ) AS INTEGER),
        b.births,
        b.status
    FROM v_world_births b
    CROSS JOIN baseline
    CROSS JOIN births_2022
    WHERE b.year > 2022
),
aligned AS (
    SELECT
        t.*,
        CASE WHEN t.year = 2022 THEN baseline.population_alive ELSE p.population END AS population_alive,
        CASE WHEN t.year = 2022 THEN 'estimate' ELSE p.status END AS population_status
    FROM trajectory t
    CROSS JOIN baseline
    JOIN v_world_population p USING (year)
)
SELECT
    a.year,
    a.cumulative_births,
    a.population_alive,
    a.cumulative_births - a.population_alive AS cumulative_deaths,
    100.0 * (a.cumulative_births - a.population_alive) / a.cumulative_births AS percent_dead,
    a.births,
    a.births_status,
    a.population_status,
    CASE
        WHEN a.year = 2022 THEN 'PRB 2022 published baseline and model population'
        WHEN a.year <= 2023 THEN 'Approximate midyear splice: PRB baseline plus UN WPP 2024 birth estimates and population'
        ELSE 'Approximate midyear splice: PRB baseline plus UN WPP 2024 medium birth and population projections'
    END AS derivation
FROM aligned a
ORDER BY a.year;

CREATE VIEW v_historical_functions AS
SELECT
    f.fit_id,
    f.name,
    f.source_id,
    f.quantity,
    f.model_id,
    l.location_key,
    f.method,
    f.start_year AS fit_start_year,
    f.end_year AS fit_end_year,
    f.input_point_count,
    f.segment_count,
    f.rmse,
    f.max_abs_error,
    s.segment_index,
    s.start_year,
    s.end_year,
    s.coefficient_a,
    s.coefficient_b,
    s.coefficient_c,
    s.coefficient_d,
    f.notes
FROM function_fits f
JOIN function_segments s USING (fit_id)
JOIN locations l USING (location_id)
ORDER BY f.fit_id, s.segment_index;

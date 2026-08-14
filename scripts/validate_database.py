#!/usr/bin/env python3
"""Validate invariants in the generated population database."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = ROOT / "data" / "human_population.sqlite3"


def scalar(connection: sqlite3.Connection, sql: str, parameters=()):
    return connection.execute(sql, parameters).fetchone()[0]


def validate(database: Path) -> list[str]:
    failures: list[str] = []
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)

    checks = [
        ("SQLite integrity", scalar(connection, "PRAGMA integrity_check") == "ok"),
        ("foreign keys", connection.execute("PRAGMA foreign_key_check").fetchone() is None),
        ("three metrics", scalar(connection, "SELECT count(*) FROM metrics") == 3),
        ("six cumulative models", scalar(connection, "SELECT count(*) FROM models") == 6),
        ("population observations", scalar(connection, "SELECT count(*) FROM observations WHERE metric_id='population'") > 50_000),
        ("birth observations", scalar(connection, "SELECT count(*) FROM observations WHERE metric_id='births'") > 20_000),
        ("model checkpoints", scalar(connection, "SELECT count(*) FROM v_cumulative_birth_models") == 48),
        ("twelve historical functions", scalar(connection, "SELECT count(*) FROM function_fits") == 12),
        ("function segment totals", scalar(connection, "SELECT count(*) FROM function_segments") == scalar(connection, "SELECT sum(segment_count) FROM function_fits")),
        ("fits reproduce anchors", scalar(connection, "SELECT max(max_abs_error) FROM function_fits") < 0.001),
        ("historical fits do not include projections", scalar(connection, "SELECT max(end_year) FROM function_fits WHERE fit_id='owid_world_population_historical'") == 2023),
        ("world population begins 10000 BCE", scalar(connection, "SELECT min(year) FROM v_world_population") == -10000),
        ("world population ends 2100", scalar(connection, "SELECT max(year) FROM v_world_population") == 2100),
        ("world births begin 1950", scalar(connection, "SELECT min(year) FROM v_world_births") == 1950),
        ("world births end 2100", scalar(connection, "SELECT max(year) FROM v_world_births") == 2100),
        ("2023 population is estimate", scalar(connection, "SELECT status FROM v_world_population WHERE year=2023") == "estimate"),
        ("2024 population is projection", scalar(connection, "SELECT status FROM v_world_population WHERE year=2024") == "projection"),
        ("2023 births are estimate", scalar(connection, "SELECT status FROM v_world_births WHERE year=2023") == "estimate"),
        ("2024 births are projection", scalar(connection, "SELECT status FROM v_world_births WHERE year=2024") == "projection"),
        ("PRB 2022 total", scalar(connection, "SELECT cumulative_births FROM v_cumulative_birth_models WHERE model_id='prb_2022' AND year=2022") == 117_020_448_575),
        ("derived trajectory ends 2100", scalar(connection, "SELECT max(year) FROM v_prb2022_un_approx_trajectory") == 2100),
        ("derived trajectory has no negative deaths", scalar(connection, "SELECT count(*) FROM v_prb2022_un_approx_trajectory WHERE cumulative_deaths < 0") == 0),
        ("no decreasing cumulative model", scalar(connection, """
            WITH ordered AS (
                SELECT model_id, year, cumulative_births,
                       lag(cumulative_births) OVER (PARTITION BY model_id ORDER BY year) AS previous
                FROM v_cumulative_birth_models
            )
            SELECT count(*) FROM ordered WHERE previous IS NOT NULL AND cumulative_births < previous
        """) == 0),
        ("no decreasing fitted cumulative segments", scalar(connection, """
            SELECT count(*) FROM function_segments s
            JOIN function_fits f USING (fit_id)
            WHERE f.quantity IN ('cumulative_births', 'cumulative_deaths')
              AND (coefficient_a < 0 OR
                   coefficient_a + coefficient_b + coefficient_c + coefficient_d < coefficient_a)
        """) == 0),
    ]
    for name, passed in checks:
        if not passed:
            failures.append(name)
    connection.close()
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", nargs="?", type=Path, default=DEFAULT_DATABASE)
    args = parser.parse_args()
    failures = validate(args.database.resolve())
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        raise SystemExit(1)
    print(f"OK: {args.database.resolve()}")


if __name__ == "__main__":
    main()

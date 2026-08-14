#!/usr/bin/env python3
"""Precalculate shape-preserving historical functions in the SQLite database."""

from __future__ import annotations

import argparse
import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = ROOT / "data" / "human_population.sqlite3"


@dataclass(frozen=True)
class Segment:
    start_year: int
    end_year: int
    a: float
    b: float
    c: float
    d: float

    def evaluate(self, year: float) -> float:
        t = (year - self.start_year) / (self.end_year - self.start_year)
        return self.a + self.b * t + self.c * t * t + self.d * t * t * t


def _same_sign(left: float, right: float) -> bool:
    return (left > 0 and right > 0) or (left < 0 and right < 0)


def _endpoint_slope(here_h: float, next_h: float, here_delta: float, next_delta: float) -> float:
    slope = ((2 * here_h + next_h) * here_delta - here_h * next_delta) / (here_h + next_h)
    if not _same_sign(slope, here_delta):
        return 0.0
    if not _same_sign(here_delta, next_delta) and abs(slope) > abs(3 * here_delta):
        return 3 * here_delta
    return slope


def pchip_segments(points: list[tuple[int, int]]) -> list[Segment]:
    """Return normalized cubic coefficients for a Fritsch-Carlson PCHIP."""
    if len(points) < 2:
        raise ValueError("A fitted function needs at least two points")
    if any(right[0] <= left[0] for left, right in zip(points, points[1:])):
        raise ValueError("Fit years must be strictly increasing")

    x = [point[0] for point in points]
    y = [float(point[1]) for point in points]
    h = [right - left for left, right in zip(x, x[1:])]
    delta = [(right - left) / width for left, right, width in zip(y, y[1:], h)]

    if len(points) == 2:
        slopes = [delta[0], delta[0]]
    else:
        slopes = [_endpoint_slope(h[0], h[1], delta[0], delta[1])]
        for index in range(1, len(points) - 1):
            before = delta[index - 1]
            after = delta[index]
            if before == 0 or after == 0 or not _same_sign(before, after):
                slopes.append(0.0)
                continue
            weight_1 = 2 * h[index] + h[index - 1]
            weight_2 = h[index] + 2 * h[index - 1]
            slopes.append((weight_1 + weight_2) / (weight_1 / before + weight_2 / after))
        slopes.append(_endpoint_slope(h[-1], h[-2], delta[-1], delta[-2]))

    result = []
    for index, width in enumerate(h):
        change = y[index + 1] - y[index]
        result.append(
            Segment(
                start_year=x[index],
                end_year=x[index + 1],
                a=y[index],
                b=width * slopes[index],
                c=3 * change - width * (2 * slopes[index] + slopes[index + 1]),
                d=-2 * change + width * (slopes[index] + slopes[index + 1]),
            )
        )
    return result


def _insert_fit(
    connection: sqlite3.Connection,
    *,
    fit_id: str,
    name: str,
    source_id: str,
    model_id: str | None,
    location_id: int,
    quantity: str,
    points: list[tuple[int, int]],
    notes: str,
) -> None:
    segments = pchip_segments(points)
    errors = []
    for index, (_, expected) in enumerate(points):
        segment = segments[min(index, len(segments) - 1)]
        errors.append(segment.evaluate(points[index][0]) - expected)
    rmse = math.sqrt(sum(error * error for error in errors) / len(errors))
    max_error = max(abs(error) for error in errors)

    connection.execute(
        """INSERT INTO function_fits
           (fit_id, name, source_id, model_id, location_id, quantity, method,
            start_year, end_year, input_point_count, segment_count, rmse,
            max_abs_error, notes)
           VALUES (?, ?, ?, ?, ?, ?, 'pchip', ?, ?, ?, ?, ?, ?, ?)""",
        (
            fit_id, name, source_id, model_id, location_id, quantity,
            points[0][0], points[-1][0], len(points), len(segments), rmse,
            max_error, notes,
        ),
    )
    connection.executemany(
        """INSERT INTO function_segments
           (fit_id, segment_index, start_year, end_year,
            coefficient_a, coefficient_b, coefficient_c, coefficient_d)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (fit_id, index, segment.start_year, segment.end_year,
             segment.a, segment.b, segment.c, segment.d)
            for index, segment in enumerate(segments)
        ],
    )


def fit_historical_models(connection: sqlite3.Connection) -> int:
    """Replace all generated historical fits and return the number inserted."""
    connection.execute("DELETE FROM function_fits")
    world_id = connection.execute(
        "SELECT location_id FROM locations WHERE location_key = 'OWID_WRL'"
    ).fetchone()[0]

    population_points = [
        tuple(row) for row in connection.execute(
            """SELECT year, population FROM v_world_population
               WHERE status != 'projection' ORDER BY year"""
        )
    ]
    _insert_fit(
        connection,
        fit_id="owid_world_population_historical",
        name="World population historical function",
        source_id="owid_population_2024",
        model_id=None,
        location_id=world_id,
        quantity="population",
        points=population_points,
        notes="Shape-preserving cubic interpolation through every non-projection OWID world population value.",
    )
    fit_count = 1

    models = connection.execute(
        "SELECT model_id, name, source_id FROM models ORDER BY model_id"
    ).fetchall()
    for model_id, model_name, source_id in models:
        rows = connection.execute(
            """SELECT year, cumulative_births, population_alive, cumulative_deaths
               FROM v_cumulative_birth_models
               WHERE model_id = ? AND source_status != 'projection'
               ORDER BY year""",
            (model_id,),
        ).fetchall()
        for quantity, column in (
            ("cumulative_births", 1),
            ("cumulative_deaths", 3),
        ):
            points = [(row[0], row[column]) for row in rows if row[column] is not None]
            if len(points) < 2:
                continue
            label = "Cumulative births" if quantity == "cumulative_births" else "Cumulative deaths"
            _insert_fit(
                connection,
                fit_id=f"{model_id}_{quantity}_historical",
                name=f"{model_name}: {label.lower()}",
                source_id=source_id,
                model_id=model_id,
                location_id=world_id,
                quantity=quantity,
                points=points,
                notes=(
                    f"Shape-preserving cubic interpolation through {model_name} published historical checkpoints. "
                    "Valid only inside the stated year interval; no extrapolation is implied."
                ),
            )
            fit_count += 1
    return fit_count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", nargs="?", type=Path, default=DEFAULT_DATABASE)
    args = parser.parse_args()
    connection = sqlite3.connect(args.database.resolve())
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        count = fit_historical_models(connection)
        connection.commit()
    finally:
        connection.close()
    print(f"Stored {count} historical functions in {args.database.resolve()}")


if __name__ == "__main__":
    main()

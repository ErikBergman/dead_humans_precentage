#!/usr/bin/env python3
"""Build the harmonized population SQLite database from published sources."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import os
import sqlite3
import tempfile
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from fit_historical_models import fit_historical_models


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE = ROOT / "data" / "human_population.sqlite3"
POPULATION_URL = "https://ourworldindata.org/grapher/population-long-run-with-projections.csv"
BIRTHS_URL = "https://ourworldindata.org/grapher/number-of-births-per-year.csv"
USER_AGENT = "dead-humans-percentage data builder/1.0 (source attribution research)"


SOURCES = [
    (
        "owid_population_2024",
        "Population, 10,000 BCE to 2100",
        "Our World in Data; HYDE; Gapminder; UN Population Division",
        2024,
        "https://ourworldindata.org/grapher/population-long-run-with-projections",
        "UN WPP (2024); HYDE (2023); Gapminder (2022); UN WPP (2024) - with major processing by Our World in Data.",
        "OWID-produced processing is CC BY 4.0; underlying third-party terms apply.",
        "Combined long-run series. Ancient values are reconstructions; 2024-2100 values are UN medium-scenario projections.",
    ),
    (
        "owid_births_2024",
        "Number of births",
        "United Nations Population Division; processed by Our World in Data",
        2024,
        "https://ourworldindata.org/grapher/number-of-births-per-year",
        "United Nations, World Population Prospects (2024) - processed by Our World in Data.",
        "UN material: CC BY 3.0 IGO; OWID processing: CC BY 4.0.",
        "Annual estimates for 1950-2023 and medium-scenario projections for 2024-2100.",
    ),
    (
        "prb_2022",
        "How Many People Have Ever Lived on Earth?",
        "Toshiko Kaneda and Carl Haub, Population Reference Bureau",
        2022,
        "https://www.prb.org/news/how-many-people-have-ever-lived-on-earth/",
        "Kaneda, Toshiko and Carl Haub (2022), How Many People Have Ever Lived on Earth?, Population Reference Bureau.",
        None,
        "Published benchmark reconstruction. Precision shown in the source is model output, not observational precision.",
    ),
    (
        "sanchez_romero_2017",
        "How many old people have ever lived?",
        "Miguel Sanchez-Romero, Dalkhat Ediev, Gustav Feichtinger, and Alexia Prskawetz",
        2017,
        "https://doi.org/10.4054/DemRes.2017.36.54",
        "Sanchez-Romero et al. (2017), Demographic Research 36(54), 1667-1702.",
        None,
        "Table A-1 harmonizes cumulative-birth calculations based on Deevey, Keyfitz, Westing, and Haub.",
    ),
    (
        "haub_2011",
        "How Many People Have Ever Lived on Earth? (2011 revision)",
        "Carl Haub, Population Reference Bureau",
        2011,
        "https://www.prb.org/news/quel-est-le-nombre-total-de-personnes-ayant-vecu-sur-la-terre/",
        "Haub, Carl (2011), How Many People Have Ever Lived on Earth?, Population Reference Bureau.",
        None,
        "Values in this database are the harmonization published by Sanchez-Romero et al. (2017).",
    ),
    (
        "keyfitz_1966",
        "How many people have lived on the earth?",
        "Nathan Keyfitz",
        1966,
        "https://doi.org/10.2307/2060184",
        "Keyfitz, Nathan (1966), Demography 3(2), 581-582.",
        None,
        "Values in this database are the harmonization published by Sanchez-Romero et al. (2017).",
    ),
    (
        "westing_1981",
        "A world in balance",
        "Arthur H. Westing",
        1981,
        "https://doi.org/10.1017/S0376892900027533",
        "Westing, Arthur H. (1981), Environmental Conservation 8(3), 177-183.",
        None,
        "Values in this database are the harmonization published by Sanchez-Romero et al. (2017).",
    ),
    (
        "deevey_1960",
        "The Human Population",
        "Edward S. Deevey Jr.",
        1960,
        "https://doi.org/10.1038/scientificamerican0960-194",
        "Deevey, Edward S. Jr. (1960), Scientific American 203(3), 194-204.",
        None,
        "Values in this database are the harmonization published by Sanchez-Romero et al. (2017).",
    ),
    (
        "bourgeois_pichat_1988",
        "From the 20th to the 21st century: Europe and its population after the year 2000",
        "Jean Bourgeois-Pichat",
        1988,
        "https://doi.org/10.3917/popu.p1988.43n1.0043",
        "Bourgeois-Pichat, Jean (1988/1989), Population, English Selection 1, 57-90.",
        None,
        "Period totals are rounded in the publication and therefore do not sum exactly to its reported 1987 total.",
    ),
]


MODELS = [
    (
        "prb_2022", "prb_2022", "PRB 2022", "Homo sapiens", -190000,
        "Piecewise population growth with assumed crude birth rates applied to benchmark periods.",
        "Begins with two people as an explicitly simplifying mathematical seed; updated lineage of the Haub model.",
    ),
    (
        "haub_2011", "haub_2011", "Haub/PRB 2011", "Homo sapiens", -50000,
        "Piecewise constant growth with period-specific crude birth rates and life expectancy.",
        "Starts at 50,000 BCE; values are harmonized in Sanchez-Romero et al. (2017).",
    ),
    (
        "keyfitz_1966", "keyfitz_1966", "Keyfitz 1966", "Broad human lineage", -1000000,
        "Piecewise exponential population growth; person-years divided by assumed life expectancy.",
        "The starting date predates Homo sapiens and therefore is not taxonomically comparable without qualification.",
    ),
    (
        "westing_1981", "westing_1981", "Westing 1981", "Homo sapiens", -298000,
        "Piecewise demographic epochs with changing life expectancy and crude birth rates.",
        "Uses six intervals through 1945 in the later harmonization.",
    ),
    (
        "deevey_1960", "deevey_1960", "Deevey 1960", "Broad early human lineage", -998040,
        "Piecewise demographic reconstruction with approximately constant rates inside eleven intervals.",
        "Starts with a comparatively large early population and predates the modern Homo sapiens boundary.",
    ),
    (
        "bourgeois_pichat_1988", "bourgeois_pichat_1988", "Bourgeois-Pichat 1988", "Humans", None,
        "Birth totals reconstructed for broad historical periods.",
        "Only period totals and their cumulative sums are stored; no annual interpolation is implied.",
    ),
]


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def count(value: str) -> int:
    number = Decimal(value)
    return int(number.to_integral_value(rounding=ROUND_HALF_UP))


def optional_number(value: str, converter):
    return None if value.strip() == "" else converter(value)


def location_key(name: str, code: str) -> str:
    return code or f"NAME::{name}"


def location_type(name: str, code: str) -> str:
    if code == "OWID_WRL" or name == "World":
        return "world"
    if code.startswith("OWID_"):
        return "aggregate"
    if code:
        return "country_or_area"
    return "aggregate_or_historical"


def upsert_location(connection: sqlite3.Connection, cache: dict[str, int], name: str, code: str) -> int:
    key = location_key(name, code)
    if key not in cache:
        cursor = connection.execute(
            "INSERT INTO locations(name, code, location_key, location_type) VALUES (?, ?, ?, ?)",
            (name, code or None, key, location_type(name, code)),
        )
        cache[key] = cursor.lastrowid
    return cache[key]


def ingest_population(connection: sqlite3.Connection, raw: bytes, release_id: str, locations: dict[str, int]) -> int:
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    expected = {"Entity", "Code", "Year", "Population", "Population (projections) (Projected)"}
    if not expected.issubset(reader.fieldnames or []):
        raise ValueError(f"Population CSV columns changed: {reader.fieldnames}")

    rows = []
    for row in reader:
        historical = row["Population"].strip()
        projected = row["Population (projections) (Projected)"].strip()
        if bool(historical) == bool(projected):
            raise ValueError(f"Expected exactly one population value: {row}")
        year = int(row["Year"])
        if projected:
            status = "projection"
            value = projected
        elif year <= 1799:
            status = "reconstruction"
            value = historical
        elif year <= 1949:
            status = "historical_estimate"
            value = historical
        else:
            status = "estimate"
            value = historical
        loc_id = upsert_location(connection, locations, row["Entity"], row["Code"])
        rows.append((loc_id, "population", year, count(value), status, "owid_population_2024", release_id))

    connection.executemany(
        """INSERT INTO observations
           (location_id, metric_id, year, value, status, source_id, release_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    return len(rows)


def ingest_births(connection: sqlite3.Connection, raw: bytes, release_id: str, locations: dict[str, int]) -> int:
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    expected = {"Entity", "Code", "Year", "Number of births", "Projected (Projected)"}
    if not expected.issubset(reader.fieldnames or []):
        raise ValueError(f"Births CSV columns changed: {reader.fieldnames}")

    rows = []
    for row in reader:
        estimated = row["Number of births"].strip()
        projected = row["Projected (Projected)"].strip()
        if bool(estimated) == bool(projected):
            raise ValueError(f"Expected exactly one births value: {row}")
        loc_id = upsert_location(connection, locations, row["Entity"], row["Code"])
        rows.append(
            (
                loc_id,
                "births",
                int(row["Year"]),
                count(projected or estimated),
                "projection" if projected else "estimate",
                "owid_births_2024",
                release_id,
            )
        )
    connection.executemany(
        """INSERT INTO observations
           (location_id, metric_id, year, value, status, source_id, release_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    return len(rows)


def ingest_checkpoints(connection: sqlite3.Connection, locations: dict[str, int]) -> int:
    world_id = upsert_location(connection, locations, "World", "OWID_WRL")
    path = ROOT / "data" / "model_checkpoints.csv"
    inserted = 0
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            cursor = connection.execute(
                """INSERT INTO observations
                   (location_id, metric_id, year, value, status, source_id, model_id, notes)
                   VALUES (?, 'cumulative_births', ?, ?, 'model_checkpoint',
                           (SELECT source_id FROM models WHERE model_id = ?), ?, ?)""",
                (
                    world_id,
                    int(row["year"]),
                    count(row["cumulative_births"]),
                    row["model_id"],
                    row["model_id"],
                    f"Published classification: {row['status']}. {row['notes']}".strip(),
                ),
            )
            connection.execute(
                """INSERT INTO cumulative_birth_checkpoint_details
                   (observation_id, date_label, population_alive, births_in_prior_interval,
                    crude_birth_rate_low, crude_birth_rate_high, life_expectancy_years,
                    source_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    cursor.lastrowid,
                    row["date_label"],
                    optional_number(row["population_alive"], count),
                    optional_number(row["births_in_prior_interval"], count),
                    optional_number(row["crude_birth_rate_low"], float),
                    optional_number(row["crude_birth_rate_high"], float),
                    optional_number(row["life_expectancy_years"], float),
                    row["status"],
                ),
            )
            inserted += 1
    return inserted


def build(database: Path, population_url: str, births_url: str) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    population_raw = download(population_url)
    births_raw = download(births_url)

    with tempfile.NamedTemporaryFile(prefix=f".{database.name}.", suffix=".tmp", dir=database.parent, delete=False) as tmp:
        temporary_path = Path(tmp.name)

    try:
        connection = sqlite3.connect(temporary_path)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript((ROOT / "data" / "schema.sql").read_text(encoding="utf-8"))
        connection.executemany("INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?, ?, ?)", SOURCES)
        connection.executemany("INSERT INTO models VALUES (?, ?, ?, ?, ?, ?, ?)", MODELS)
        connection.executemany(
            "INSERT INTO metrics VALUES (?, ?, ?, ?)",
            [
                ("population", "Population", "people", "People alive at the population reference date."),
                ("births", "Annual live births", "births", "Live births during the calendar year."),
                ("cumulative_births", "Cumulative humans ever born", "people", "Modelled cumulative births through the checkpoint date."),
            ],
        )

        releases = [
            (
                "owid_population_csv_retrieval",
                "owid_population_2024",
                "OWID long-run population Grapher CSV",
                population_url,
                retrieved_at,
                hashlib.sha256(population_raw).hexdigest(),
                "text/csv",
                "Downloaded by scripts/build_database.py; raw bytes are represented by this checksum.",
            ),
            (
                "owid_births_csv_retrieval",
                "owid_births_2024",
                "OWID annual births Grapher CSV",
                births_url,
                retrieved_at,
                hashlib.sha256(births_raw).hexdigest(),
                "text/csv",
                "Downloaded by scripts/build_database.py; raw bytes are represented by this checksum.",
            ),
        ]
        connection.executemany("INSERT INTO releases VALUES (?, ?, ?, ?, ?, ?, ?, ?)", releases)

        locations: dict[str, int] = {}
        population_count = ingest_population(connection, population_raw, releases[0][0], locations)
        births_count = ingest_births(connection, births_raw, releases[1][0], locations)
        checkpoint_count = ingest_checkpoints(connection, locations)
        historical_fit_count = fit_historical_models(connection)

        metadata = {
            "schema_version": "2",
            "built_at_utc": retrieved_at,
            "year_encoding": "Astronomical integer convention in imported/model series: negative=BCE, positive=CE; year 0 is retained only where a source model uses it.",
            "population_observation_count": str(population_count),
            "birth_observation_count": str(births_count),
            "cumulative_birth_checkpoint_count": str(checkpoint_count),
            "historical_function_count": str(historical_fit_count),
            "warning": "Prehistoric values are model reconstructions, not observed counts. Do not average models without an explicit statistical rationale.",
        }
        connection.executemany("INSERT INTO metadata VALUES (?, ?)", metadata.items())
        connection.commit()
        connection.execute("PRAGMA optimize")
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {integrity}")
        connection.close()
        os.replace(temporary_path, database)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--population-url", default=POPULATION_URL)
    parser.add_argument("--births-url", default=BIRTHS_URL)
    args = parser.parse_args()
    build(args.database.resolve(), args.population_url, args.births_url)
    print(args.database.resolve())


if __name__ == "__main__":
    main()

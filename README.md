# Dead Humans Percentage

A data-backed population explorer for studying what share of all humans ever born are dead at a given point in time.

The repository currently contains the harmonized data layer. It combines long-run population reconstructions, modern population and birth estimates, UN projections, and several competing models of cumulative humans ever born. The graph viewer will be built on top of this database.

## Database

The generated SQLite database is [`data/human_population.sqlite3`](data/human_population.sqlite3). It contains:

- Population by country, area, aggregate, and world from 10,000 BCE through 2100.
- Annual live births from 1950 through 2100.
- Estimate/projection boundaries preserved explicitly.
- 48 cumulative-birth checkpoints from six published model series.
- Model assumptions, citations, URLs, retrieval timestamps, and source-file SHA-256 checksums.
- Read-oriented views for the future graph viewer.

Prehistoric values are reconstructions, not observations. The database deliberately keeps the models separate and does not create a misleading average.

See [`data/README.md`](data/README.md) for the schema, year conventions, provenance, limitations, and example queries.

## Rebuild

The builder uses only the Python standard library and downloads the two current OWID Grapher CSV files:

```bash
python3 scripts/build_database.py
python3 scripts/validate_database.py
```

Every retrieval is recorded in the `releases` table with its URL, UTC timestamp, and SHA-256 checksum. A rebuild may therefore produce updated values if an upstream dataset changes.

## Quick query

```bash
sqlite3 -header -column data/human_population.sqlite3 \
  "SELECT year, cumulative_births, population_alive, round(percent_dead, 2)
   FROM v_prb2022_un_approx_trajectory
   WHERE year IN (2022, 2050, 2100);"
```

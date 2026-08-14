# Harmonized population database

`human_population.sqlite3` is the canonical application database. `schema.sql` defines it, `model_checkpoints.csv` is the reviewable seed data for published cumulative-birth models, and `../scripts/build_database.py` imports the annual upstream series.

## Contents

### Annual observations

The `observations` table stores three metrics:

| Metric | Coverage | Meaning |
|---|---|---|
| `population` | 10,000 BCE–2100 | People alive at the population reference date |
| `births` | 1950–2100 | Live births during the calendar year |
| `cumulative_births` | Model-dependent checkpoints | All people born through a published checkpoint |

Population and births are distributed through Our World in Data. The population series combines HYDE 3.3, Gapminder v7, and UN World Population Prospects 2024. The births series is based on UN WPP 2024. Source records, citations, and licensing notes are stored in `sources`; exact downloads and checksums are stored in `releases`.

### Cumulative-birth models

The models remain independent:

- PRB 2022
- Haub/PRB 2011
- Keyfitz 1966
- Westing 1981
- Deevey 1960
- Bourgeois-Pichat 1988

`cumulative_birth_checkpoint_details` preserves each checkpoint's displayed date, model population, births in the preceding interval, crude-birth-rate assumption, and life-expectancy assumption when published. The older Haub, Keyfitz, Westing, and Deevey values are the harmonization reported in Sanchez-Romero et al. (2017), Table A-1.

These are scenario outputs. Their spread is not a statistical confidence interval, and the database does not interpolate or average them.

### Precalculated historical functions

`function_fits` and `function_segments` turn the historical world-population series and each published cumulative-birth/death checkpoint series into evaluable piecewise functions. They use a shape-preserving piecewise cubic Hermite interpolating polynomial (PCHIP). This method passes through every source value, preserves local monotonicity, and avoids the oscillation of a single high-degree polynomial.

Every segment uses the normalized equation:

```text
t = (year - start_year) / (end_year - start_year)
y = a + b*t + c*t^2 + d*t^3
```

The coefficients `a` through `d` are stored in `function_segments`. Fits are defined only on their stored inclusive interval; extrapolation is deliberately unsupported. The world population fit stops at the final estimate in 2023, and cumulative-model fits exclude checkpoints classified as projections.

## Year convention

Years are signed integers:

- Negative values represent BCE years: `-8000` means 8,000 BCE.
- Positive values represent CE years.
- Year `0` is retained only where an original mathematical model uses it. Historical BCE/CE calendars do not contain a year zero.

Use `date_label` from `cumulative_birth_checkpoint_details` when displaying model checkpoints to users.

## Main tables

| Table | Purpose |
|---|---|
| `sources` | Publications and data providers |
| `releases` | Retrieved artifacts with checksums |
| `models` | Model scope and methodology |
| `locations` | Harmonized geographic entities and aggregates |
| `metrics` | Metric definitions and units |
| `observations` | Normalized numeric time-series values |
| `cumulative_birth_checkpoint_details` | Assumptions attached to model checkpoints |
| `function_fits` | Fit identity, provenance, validity interval, and diagnostics |
| `function_segments` | Precalculated piecewise-cubic coefficients |
| `metadata` | Build and schema metadata |

## Application views

| View | Intended use |
|---|---|
| `v_world_population` | Long-run world population line |
| `v_world_births` | Modern and projected annual births |
| `v_world_demography` | Population and births aligned by year |
| `v_cumulative_birth_models` | Published model checkpoints and implied dead share |
| `v_prb2022_un_approx_trajectory` | Approximate PRB 2022 cumulative baseline extended with UN WPP 2024 births through 2100 |
| `v_historical_functions` | Historical fit metadata and coefficients |

The derived trajectory starts with PRB's published mid-2022 cumulative total and its own 2022 population. Later rows add UN WPP 2024 births using a midyear approximation: half of the starting year, all intervening years, and half of the displayed year. They use matching UN/OWID midyear population values. This splice is explicitly approximate because PRB and UN use different revisions and the source does not specify a day-level cumulative-birth timestamp. It does not use PRB's older WPP 2022 future projections, although those published checkpoints remain available in the PRB model.

## Example queries

World population:

```sql
SELECT year, population, status
FROM v_world_population
ORDER BY year;
```

Compare prehistoric checkpoints:

```sql
SELECT model_name, date_label, cumulative_births
FROM v_cumulative_birth_models
WHERE year BETWEEN -10000 AND -5000
ORDER BY year, model_name;
```

Modern/future dead percentage:

```sql
SELECT year, cumulative_births, population_alive,
       cumulative_deaths, percent_dead
FROM v_prb2022_un_approx_trajectory
ORDER BY year;
```

Inspect provenance:

```sql
SELECT r.release_id, r.download_url, r.retrieved_at, r.sha256, s.citation
FROM releases r
JOIN sources s USING (source_id);
```

## Important limitations

1. Ancient population values are scholarly reconstructions and become progressively less certain farther into prehistory.
2. Cumulative-birth models use incompatible definitions of “human.” Some begin with Homo sapiens; Keyfitz and Deevey extend into earlier human lineages.
3. Early birth rates, life expectancy, population bottlenecks, and interpolation methods are assumed rather than observed.
4. `population_alive` attached to a cumulative checkpoint is that model's own population assumption. It should not be silently replaced with an OWID population estimate when calculating the model's historical dead share.
5. UN values through 2023 are estimates; values from 2024 onward are projections. The database preserves that distinction in `status`.
6. OWID asks downstream users to credit both OWID and the underlying providers. Review `sources.license` before redistribution.

## Validation

Run:

```bash
python3 scripts/validate_database.py
```

Validation covers SQLite integrity and foreign keys, expected coverage, estimate/projection boundaries, the PRB 2022 anchor, cumulative monotonicity, and nonnegative derived death counts.

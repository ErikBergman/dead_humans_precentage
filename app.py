from __future__ import annotations

import sqlite3
from pathlib import Path

from flask import Flask, abort, g, jsonify, render_template, request


ROOT = Path(__file__).resolve().parent
DEFAULT_DATABASE = ROOT / "data" / "human_population.sqlite3"


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(DATABASE=str(DEFAULT_DATABASE))
    if test_config:
        app.config.update(test_config)

    def asset_version(filename: str) -> int:
        return (ROOT / "static" / filename).stat().st_mtime_ns

    app.jinja_env.globals["asset_version"] = asset_version

    def get_db() -> sqlite3.Connection:
        if "database" not in g:
            database = Path(app.config["DATABASE"])
            if not database.exists():
                abort(503, description="Population database has not been built")
            connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
            connection.row_factory = sqlite3.Row
            g.database = connection
        return g.database

    @app.teardown_appcontext
    def close_db(_exception=None) -> None:
        connection = g.pop("database", None)
        if connection is not None:
            connection.close()

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/health")
    def health():
        integrity = get_db().execute("PRAGMA quick_check").fetchone()[0]
        return jsonify(status="ok" if integrity == "ok" else "error", database=integrity)

    @app.get("/api/locations")
    def locations():
        query = request.args.get("q", "").strip()
        rows = get_db().execute(
            """SELECT location_key, name, code, location_type
               FROM locations
               WHERE (? = '' OR name LIKE '%' || ? || '%' OR code LIKE ? || '%')
               ORDER BY CASE WHEN location_type = 'world' THEN 0
                             WHEN location_type = 'country_or_area' THEN 1 ELSE 2 END,
                        name
               LIMIT 100""",
            (query, query, query),
        ).fetchall()
        return jsonify([dict(row) for row in rows])

    @app.get("/api/population")
    def population():
        key = request.args.get("location", "OWID_WRL")
        rows = get_db().execute(
            """SELECT o.year, o.value, o.status, o.is_interpolated
               FROM observations o
               JOIN locations l USING (location_id)
               WHERE l.location_key = ? AND o.metric_id = 'population'
                     AND o.model_id IS NULL
               ORDER BY o.year""",
            (key,),
        ).fetchall()
        if not rows:
            abort(404, description=f"Unknown location or no population series: {key}")
        return jsonify(location=key, unit="people", points=[dict(row) for row in rows])

    @app.get("/api/births")
    def births():
        key = request.args.get("location", "OWID_WRL")
        rows = get_db().execute(
            """SELECT o.year, o.value, o.status
               FROM observations o
               JOIN locations l USING (location_id)
               WHERE l.location_key = ? AND o.metric_id = 'births'
                     AND o.model_id IS NULL
               ORDER BY o.year""",
            (key,),
        ).fetchall()
        if not rows:
            abort(404, description=f"Unknown location or no births series: {key}")
        return jsonify(location=key, unit="births", points=[dict(row) for row in rows])

    @app.get("/api/cumulative-models")
    def cumulative_models():
        connection = get_db()
        models = connection.execute(
            """SELECT model_id, name, population_scope, start_year, methodology, notes
               FROM models ORDER BY name"""
        ).fetchall()
        result = []
        for model in models:
            points = connection.execute(
                """SELECT year, date_label, cumulative_births, population_alive,
                          cumulative_deaths, percent_dead, births_in_prior_interval,
                          crude_birth_rate_low, crude_birth_rate_high,
                          life_expectancy_years, source_status
                   FROM v_cumulative_birth_models
                   WHERE model_id = ? ORDER BY year""",
                (model["model_id"],),
            ).fetchall()
            item = dict(model)
            item["points"] = [dict(point) for point in points]
            result.append(item)
        return jsonify(result)

    @app.get("/api/trajectory")
    def trajectory():
        rows = get_db().execute(
            """SELECT year, cumulative_births, population_alive, cumulative_deaths,
                      percent_dead, births, births_status, population_status, derivation
               FROM v_prb2022_un_approx_trajectory ORDER BY year"""
        ).fetchall()
        return jsonify(
            model="prb_2022_un_approx",
            unit="people",
            approximate=True,
            points=[dict(row) for row in rows],
        )

    @app.get("/api/historical-functions")
    def historical_functions():
        connection = get_db()
        model_id = request.args.get("model")
        fits = connection.execute(
            """SELECT fit_id, name, source_id, model_id, location_key, quantity,
                      method, fit_start_year AS start_year, fit_end_year AS end_year,
                      input_point_count, segment_count, rmse, max_abs_error, notes
               FROM v_historical_functions
               WHERE segment_index = 0
                 AND (? IS NULL OR model_id IS NULL OR model_id = ?)
               ORDER BY quantity, model_id""",
            (model_id, model_id),
        ).fetchall()
        result = []
        for fit in fits:
            item = dict(fit)
            segments = connection.execute(
                """SELECT segment_index, start_year, end_year,
                          coefficient_a, coefficient_b, coefficient_c, coefficient_d
                   FROM function_segments WHERE fit_id = ? ORDER BY segment_index""",
                (fit["fit_id"],),
            ).fetchall()
            item["segments"] = [dict(segment) for segment in segments]
            item["anchor_years"] = [segments[0]["start_year"], *[segment["end_year"] for segment in segments]]
            result.append(item)
        return jsonify(
            formula="y = a + b*t + c*t^2 + d*t^3; t = (year - start_year) / (end_year - start_year)",
            extrapolation=False,
            fits=result,
        )

    @app.get("/api/sources")
    def sources():
        rows = get_db().execute(
            """SELECT source_id, title, authors_or_organization, publication_year,
                      url, citation, license, notes
               FROM sources ORDER BY publication_year DESC, source_id"""
        ).fetchall()
        return jsonify([dict(row) for row in rows])

    @app.errorhandler(404)
    @app.errorhandler(503)
    def api_error(error):
        if request.path.startswith("/api/"):
            return jsonify(error=error.description), error.code
        return error

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)

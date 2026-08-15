from __future__ import annotations

import unittest

from app import create_app


class AppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.client = create_app({"TESTING": True}).test_client()

    def test_index(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Humanity, Counted", response.data)
        self.assertIn(b'role="progressbar"', response.data)
        self.assertIn(b"/static/app.js?v=", response.data)
        self.assertIn(b'id="scenario-form"', response.data)
        self.assertIn(b'value="100"', response.data)
        self.assertIn(b"Global baby boom", response.data)
        self.assertIn(b"Global total extinction catastrophe", response.data)
        self.assertIn(b"Slow population peak and decline", response.data)
        self.assertIn(b"Scenario population", response.data)
        self.assertIn(b'id="percent-axis-button"', response.data)

    def test_health(self) -> None:
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["status"], "ok")

    def test_scenario_math_is_served(self) -> None:
        response = self.client.get("/static/app.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"function pulseIntegral", response.data)
        self.assertIn(b"function smoothstep", response.data)
        self.assertIn(b"scenarioMultiplier", response.data)
        self.assertIn(b"function percentDeadSeries", response.data)
        self.assertIn(b"function scenarioAnnualBirths", response.data)
        self.assertIn(b"scenarioPercentCurve", response.data)
        response.close()

    def test_world_population(self) -> None:
        response = self.client.get("/api/population")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["location"], "OWID_WRL")
        self.assertEqual(response.json["points"][0]["year"], -10000)
        self.assertEqual(response.json["points"][-1]["year"], 2100)

    def test_models_and_trajectory(self) -> None:
        models = self.client.get("/api/cumulative-models").json
        trajectory = self.client.get("/api/trajectory").json
        self.assertEqual(len(models), 6)
        self.assertTrue(trajectory["approximate"])
        self.assertEqual(trajectory["points"][0]["year"], 2022)
        self.assertEqual(trajectory["points"][-1]["year"], 2100)

    def test_historical_functions(self) -> None:
        payload = self.client.get("/api/historical-functions?model=prb_2022").json
        self.assertFalse(payload["extrapolation"])
        self.assertIn("t =", payload["formula"])
        self.assertEqual(len(payload["fits"]), 3)
        cumulative = next(fit for fit in payload["fits"] if fit["quantity"] == "cumulative_births")
        self.assertEqual(cumulative["method"], "pchip")
        self.assertEqual(cumulative["anchor_years"][0], -190000)
        self.assertEqual(cumulative["anchor_years"][-1], 2022)
        self.assertEqual(len(cumulative["segments"]), cumulative["segment_count"])

    def test_unknown_location(self) -> None:
        response = self.client.get("/api/population?location=not-real")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.json)


if __name__ == "__main__":
    unittest.main()

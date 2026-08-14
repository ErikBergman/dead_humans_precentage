from __future__ import annotations

import unittest

from scripts.fit_historical_models import pchip_segments


class PchipTestCase(unittest.TestCase):
    def test_segments_reproduce_every_anchor(self) -> None:
        points = [(-10_000, 1_000), (-5_000, 3_000), (0, 10_000), (2_000, 50_000)]
        segments = pchip_segments(points)
        self.assertEqual(len(segments), len(points) - 1)
        self.assertAlmostEqual(segments[0].evaluate(points[0][0]), points[0][1])
        for segment, point in zip(segments, points[1:]):
            self.assertAlmostEqual(segment.evaluate(point[0]), point[1])

    def test_monotone_inputs_do_not_overshoot(self) -> None:
        points = [(-100, 2), (0, 5), (10, 6), (11, 20)]
        for segment in pchip_segments(points):
            values = [segment.evaluate(segment.start_year + (segment.end_year - segment.start_year) * step / 100) for step in range(101)]
            self.assertGreaterEqual(min(values), segment.a - 1e-9)
            self.assertLessEqual(max(values), segment.evaluate(segment.end_year) + 1e-9)

    def test_two_points_reduce_to_a_line(self) -> None:
        segment = pchip_segments([(0, 10), (20, 30)])[0]
        self.assertAlmostEqual(segment.evaluate(10), 20)
        self.assertAlmostEqual(segment.c, 0)
        self.assertAlmostEqual(segment.d, 0)


if __name__ == "__main__":
    unittest.main()

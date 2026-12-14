# SPDX-License-Identifier: Apache-2.0
"""An ellipse without a recorded orientation takes it from its axis lines."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from f2s.translate.sketch import _ellipse_axis_from_lines  # noqa: E402

ELLIPSE = {
    "type": "ellipse",
    "construction": False,
    "center": [-212.0, 180.0],
    "major_radius_mm": 90.0,
    "minor_radius_mm": 75.0,
    "major_end": [-212.0, 180.0],
    "orientation_unrecorded": True,
}


def line(a, b, cons=True):
    return {"type": "line", "construction": cons, "start": a, "end": b}


class EllipseAxis(unittest.TestCase):
    def test_major_axis_from_the_long_line(self):
        curves = [line([-122.0, 180.0], [-302.0, 180.0]), line([-212.0, 255.0], [-212.0, 105.0]), ELLIPSE]
        got = _ellipse_axis_from_lines(ELLIPSE, curves)
        self.assertEqual(got["major_end"], [-302.0, 180.0])
        self.assertNotIn("orientation_unrecorded", got)

    def test_without_axis_lines_it_stays(self):
        self.assertIs(_ellipse_axis_from_lines(ELLIPSE, [ELLIPSE]), ELLIPSE)

    def test_drawn_lines_do_not_count(self):
        curves = [line([-122.0, 180.0], [-302.0, 180.0], cons=False), ELLIPSE]
        self.assertIs(_ellipse_axis_from_lines(ELLIPSE, curves), ELLIPSE)


if __name__ == "__main__":
    unittest.main()

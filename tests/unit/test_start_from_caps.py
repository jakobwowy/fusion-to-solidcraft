# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.translate.extrude import _start_from_caps

XY = {"origin": [0, 0, 0], "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]}


def plane(z, nz=1.0):
    return {"surface": {"type": "Plane", "origin": [0, 0, z], "normal": [0, 0, nz]}}


def side():
    return {"surface": {"type": "Plane", "origin": [0, -4, 0], "normal": [0, -1, 0]}}


class StartFromCaps(unittest.TestCase):
    def test_caps_the_distance_apart_give_the_start(self):
        # CNC-SpindleControlUnit Extrusion3: caps at z = 7.5 and 11.5, 4 mm
        step = {"distance": {"value_mm": 4.0}, "x": {"faces": [plane(11.5), side(), plane(7.5)]}}
        self.assertEqual(_start_from_caps(step, XY), "7.5 mm")

    def test_negative_distance(self):
        # BenchDogProject Extrude3: -2 mm, caps at z = -10 and -12
        step = {"distance": {"value_mm": -2.0}, "x": {"faces": [plane(-10, -1), plane(-12, -1)]}}
        self.assertEqual(_start_from_caps(step, XY), "-10.0 mm")

    def test_two_fitting_pairs_say_nothing(self):
        step = {"distance": {"value_mm": 2.0}, "x": {"faces": [plane(0), plane(2), plane(4)]}}
        self.assertIsNone(_start_from_caps(step, XY))

    def test_join_keeps_only_the_end_cap(self):
        # SchraubstockMod Extrusion3: joined from the top of a 5 mm body, 14 mm up to z = 19
        step = {"operation": "0", "distance": {"value_mm": 14.0}, "x": {"faces": [plane(19)]}}
        self.assertEqual(_start_from_caps(step, XY), "5.0 mm")

    def test_new_body_with_one_cap_says_nothing(self):
        step = {"operation": "3", "distance": {"value_mm": 14.0}, "x": {"faces": [plane(19)]}}
        self.assertIsNone(_start_from_caps(step, XY))


if __name__ == "__main__":
    unittest.main()

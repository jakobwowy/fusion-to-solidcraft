# SPDX-License-Identifier: Apache-2.0
"""18 Dec: steps that built but not as Fusion had them (revolve axis, hole depth, loft targets)."""

import unittest

from f2s.translate.revolve import _axis_of_faces, _same_line


class RevolveAxis(unittest.TestCase):
    def test_axis_shared_by_the_revolved_faces(self):
        step = {
            "x": {
                "faces": [
                    {"surface": {"type": "Cylinder", "origin": [0, 0, 9.5], "axis": [0, 0, -1]}},
                    {"surface": {"type": "Cone", "origin": [0, 0, -14.5], "axis": [0, 0, -1]}},
                    {"surface": {"type": "Plane", "origin": [-6, 0, 19.5], "normal": [0, 0, 1]}},
                ]
            }
        }
        ax = _axis_of_faces(step, {})
        self.assertEqual(ax["dir"], [0.0, 0.0, -1.0])
        self.assertTrue(_same_line(ax, {"origin": [0, 0, 3], "dir": [0, 0, 2]}))
        self.assertFalse(_same_line(ax, {"origin": [1.575, 0, 0], "dir": [0, 0, 1]}))

    def test_two_axes_give_none(self):
        step = {
            "x": {
                "faces": [
                    {"surface": {"type": "Cylinder", "origin": [0, 0, 0], "axis": [0, 0, 1]}},
                    {"surface": {"type": "Cylinder", "origin": [5, 0, 0], "axis": [0, 0, 1]}},
                ]
            }
        }
        self.assertIsNone(_axis_of_faces(step, {}))


if __name__ == "__main__":
    unittest.main()

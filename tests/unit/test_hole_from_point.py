# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.translate.holes import emit_hole


def hole_step(extent):
    # DewaltTauchsägeSchieneSystem, Endstück Hole1: drilled from a sketch point inside the body
    return {
        "index": 19,
        "name": "Hole1",
        "x": {
            "props": {
                "direction": {"_": "vector", "v": [1.0, 0.0, 0.0]},
                "extentDefinition": extent,
                "holeDiameter": {"_": "parameter", "name": "d646", "expression": "8.1 mm", "value": 0.81, "unit": "mm"},
                "holePositionDefinition": {"_": "object", "type": "SketchPointHolePositionDefinition"},
                "holeType": 0,
                "position": {"_": "point", "mm": [0.0, -40.0, 13.15]},
            }
        },
    }


class HoleFromPoint(unittest.TestCase):
    def test_through_all_starts_at_the_point(self):
        out = []
        emit_hole(hole_step({"_": "object", "type": "AllExtentDefinition"}), out, {})
        p = out[0]["params"]
        self.assertTrue(p.get("from_position"))
        self.assertNotIn("measure_from", p)

    def test_depth_keeps_measuring_from_the_point(self):
        out = []
        ext = {"_": "object", "type": "DistanceExtentDefinition", "distance": {"_": "parameter", "name": "d1", "expression": "6 mm", "value": 0.6, "unit": "mm"}}
        emit_hole(hole_step(ext), out, {})
        p = out[0]["params"]
        self.assertEqual(p.get("measure_from"), "position")
        self.assertNotIn("from_position", p)


if __name__ == "__main__":
    unittest.main()

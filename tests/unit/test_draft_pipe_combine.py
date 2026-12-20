# SPDX-License-Identifier: Apache-2.0
import math
import unittest

from f2s.translate.bodies import _tools_left_alone
from f2s.translate.edges import _undrafted
from f2s.translate.sweep import emit_pipe


class Undrafted(unittest.TestCase):
    def test_drafted_cylinder_point_goes_back_to_its_radius(self):
        # AbsaugungSchlauchAnschluss100mm Verjüngung1: r 50.5 at the neutral plane x=-60, 2 deg
        face = {"surface": {"type": "Cone", "origin": [-60.0, 0.0, 0.0], "axis": [-1.0, 0.0, 0.0]}}
        p = [-34.293324193, 0.0, -51.3976969]
        q = _undrafted(face, p, [-60.0, 0.0, 0.0], [1.0, 0.0, 0.0], math.tan(math.radians(2)), 1.0)
        self.assertAlmostEqual(math.hypot(q[1], q[2]), 50.5, places=3)
        self.assertAlmostEqual(q[0], p[0])

    def test_face_of_other_kind_keeps_its_point(self):
        p = [1.0, 2.0, 3.0]
        self.assertEqual(
            _undrafted({"surface": {"type": "NurbsSurface"}}, p, [0, 0, 0], [0, 0, 1], 0.1, 1.0), p
        )


class ToolsLeftAlone(unittest.TestCase):
    def test_tool_unchanged_after_the_step_did_not_take_part(self):
        box = [[-6.0, 30.5, -6.0], [6.0, 39.1, 6.0]]
        step = {"bodies_after": [{"name": "Körper5", "volume_mm3": 761.321147, "bbox_mm": box}]}
        ins = {
            "toolBodies": {
                "items": [
                    {"body": {"name": "Körper1", "volume_mm3": 182.0, "bbox_mm": [[0, 0, 0], [1, 1, 1]]}},
                    {"body": {"name": "Körper2", "volume_mm3": 761.321147, "bbox_mm": box}},
                ]
            }
        }
        self.assertEqual(_tools_left_alone(step, ins, ["Körper1", "Körper2"]), ["Körper2"])


class Pipe(unittest.TestCase):
    def step(self, **props):
        base = {
            "sectionType": 0,
            "distanceOne": {"value": 1.0},
            "sectionSize": {"expression": "104 mm"},
            "isHollow": True,
            "sectionThickness": {"expression": "2 mm"},
        }
        base.update(props)
        path = {"count": 1, "items": [{"entity": {"_": "sketch_entity", "sketch": "S", "token": "t"}}]}
        return {"operation": "3", "x": {"props": base, "inputs": {"path": path}}}

    def ctx(self):
        return {"curve_ids": {"S": {"t": "a1"}}, "sc_sketch": {"S": "S"}}

    def test_hollow_circular_pipe(self):
        out = []
        emit_pipe(self.step(), out, self.ctx())
        p = out[0]["params"]
        self.assertEqual(out[0]["command"], "solid.pipe")
        self.assertEqual((p["diameter"], p["wall"], p["path"]), ("104 mm", "2 mm", ["a1"]))

    def test_partial_length_not_translated(self):
        from f2s.errors import Skip

        with self.assertRaises(Skip):
            emit_pipe(self.step(distanceOne={"value": 0.5}), [], self.ctx())


if __name__ == "__main__":
    unittest.main()

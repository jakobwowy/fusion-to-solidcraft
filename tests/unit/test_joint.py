# SPDX-License-Identifier: Apache-2.0
import math
import unittest

from f2s.errors import Skip
from f2s.translate.joint import emit_joint, motion

I = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def rz(deg, tx_cm=0.0):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [c, -s, 0, tx_cm, s, c, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def apply(m, p):
    return [sum(m[i][k] * p[k] for k in range(3)) + m[i][3] for i in range(3)]


CTX = {
    "schema": 30,
    "fusion_bodies": [
        {"name": "Körper1", "component": "case", "solid": True},
        {"name": "Körper1 [EndstückWeiblich]", "component": "EndstückWeiblich", "solid": True},
        {"name": "Körper4", "component": "Rotator", "solid": True},
    ],
    "names": {"Körper1": "Body2", "Körper1 [EndstückWeiblich]": "Body5", "Körper4": "Body1"},
}


class Joint(unittest.TestCase):
    def test_motion_is_relative_to_the_old_placement(self):
        # placed at x=1 cm turned 0, moved to x=1 cm turned 90: a point at the placement's
        # origin stays, a point 10 mm out along x goes to 10 mm out along y
        m = motion(rz(0, 1.0), rz(90, 1.0))
        p = apply(m, [10.0, 0, 0])
        self.assertAlmostEqual(p[0], 10.0)
        self.assertAlmostEqual(p[1], 0.0)
        q = apply(m, [20.0, 0, 0])
        self.assertAlmostEqual(q[0], 10.0)
        self.assertAlmostEqual(q[1], 10.0)

    def test_moves_the_bodies_of_the_placement_and_what_is_inside(self):
        out = []
        step = {
            "occurrences_moved": [
                {
                    "full_path": "case:1",
                    "component": "case",
                    "linked": False,
                    "before": I,
                    "after": rz(270),
                    "inside": ["EndstückWeiblich"],
                }
            ]
        }
        rec = emit_joint(step, out, dict(CTX))
        self.assertEqual(rec, {"moved": 1})
        self.assertEqual(out[0]["command"], "solid.move")
        self.assertEqual(out[0]["params"]["bodies"], ["Body2", "Body5"])
        self.assertEqual(len(out[0]["params"]["matrix"]), 16)

    def test_body_fusion_shows_unmoved_stays(self):
        box = [[0, 0, 0], [1, 1, 1]]
        c = dict(CTX, fusion_bodies=[dict(b, bbox_mm=box) for b in CTX["fusion_bodies"]])
        step = {
            "occurrences_moved": [
                {
                    "full_path": "case:1",
                    "component": "case",
                    "linked": False,
                    "before": I,
                    "after": rz(90),
                    "inside": ["EndstückWeiblich"],
                }
            ],
            "bodies_after": [
                {"name": "Körper1", "bbox_mm": [[-1, 0, 0], [0, 1, 1]]},
                {"name": "Körper1 [EndstückWeiblich]", "bbox_mm": box},
            ],
        }
        out = []
        emit_joint(step, out, c)
        self.assertEqual(out[0]["params"]["bodies"], ["Body2"])

    def test_linked_placement_is_set_directly(self):
        out = []
        c = dict(CTX, linked_placements={"VentilMotor:1": "VentilMotor:1"})
        step = {
            "occurrences_moved": [
                {"full_path": "VentilMotor:1", "linked": True, "before": I, "after": rz(0, 2.0)}
            ]
        }
        emit_joint(step, out, c)
        self.assertEqual(out[0]["command"], "occurrence.move")
        self.assertEqual(out[0]["params"]["to_matrix"][0][3], 20.0)

    def test_old_extract_says_why(self):
        with self.assertRaises(Skip) as e:
            emit_joint({}, [], dict(CTX, schema=29))
        self.assertIn("schema < 30", str(e.exception))

    def test_nothing_moved(self):
        out = []
        self.assertEqual(emit_joint({}, out, dict(CTX)), {"moved": 0})
        self.assertEqual(out, [])


if __name__ == "__main__":
    unittest.main()

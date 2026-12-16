# SPDX-License-Identifier: Apache-2.0
"""Editability and final deviation (f2s.impact)."""

import unittest

from f2s.impact import changed_bodies, editability, final_deviation


def body(name, vol, comp="Root"):
    return {"name": name, "component": comp, "solid": True, "volume_mm3": vol, "area_mm2": vol, "faces": 6}


class Editability(unittest.TestCase):
    def setUp(self):
        # A is made and changed twice, B is made once; step 3 changes A again
        self.timeline = [
            {"bodies_after": [body("A", 10)]},
            {"bodies_after": [body("A", 10), body("B", 5)]},
            {"bodies_after": [body("A", 8), body("B", 5)]},
            {"bodies_after": [body("A", 7), body("B", 5)]},
            {"bodies_after": [body("A", 7), body("B", 5)]},
        ]

    def test_changed_bodies(self):
        ch = changed_bodies(self.timeline)
        self.assertEqual([len(c) for c in ch], [1, 1, 1, 1, 0])

    def test_frozen_step_makes_the_history_of_its_body_ineffective(self):
        steps = [{"index": i, "status": "translated"} for i in range(5)]
        steps[3]["status"] = "frozen"
        got = editability(self.timeline, steps)
        self.assertEqual(steps[3]["dead_steps"], [0, 2])  # A's history; B (step 1) stays
        self.assertEqual(got, {"steps_with_effect": 4, "editable": 1, "ineffective": 2, "editable_share": 0.25})

    def test_nothing_frozen(self):
        steps = [{"index": i, "status": "translated"} for i in range(5)]
        self.assertEqual(editability(self.timeline, steps)["editable"], 4)


class FinalDeviation(unittest.TestCase):
    def test_matching_design_has_none(self):
        self.assertIsNone(final_deviation({"final_bodies_match": True}))

    def test_sizes(self):
        cov = {
            "final_bodies_match": False,
            "fusion_final_volume_mm3": 1000.0,
            "fusion_final_bodies": 3,
            "verify": {"volume_mm3": 1100.0, "bodies": 2},
            "steps": [
                {
                    "lockstep": {
                        "fusion_bodies": 3,
                        "matched": 1,
                        "why": ["K [x]: nearest is K, extent off by 3.100 mm, volume 140.0 vs 100.0 mm3 (+40 %)"],
                    }
                }
            ],
        }
        self.assertEqual(
            final_deviation(cov),
            {"volume_pct": 10.0, "bodies": -1, "max_offset_mm": 3.1, "max_body_volume_pct": 40.0, "bodies_unpaired": 2},
        )


if __name__ == "__main__":
    unittest.main()

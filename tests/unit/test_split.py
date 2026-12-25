# SPDX-License-Identifier: Apache-2.0
"""Splitting an assembly timeline into one timeline per local component (f2s.split)."""

import unittest

from f2s.split import part_timeline, plan

I = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
MOVED = [1.0, 0.0, 0.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def body(name, comp, vol):
    return {
        "name": name,
        "component": comp,
        "solid": True,
        "volume_mm3": vol,
        "area_mm2": 1.0,
        "bbox_mm": [[0, 0, 0], [1, 1, 1]],
    }


def doc():
    a = body("A", "Part", 100.0)
    other = body("O", "Other", 50.0)
    helper = body("H", "Part", 7.0)
    return {
        "name": "Asm",
        "timeline": [
            {
                "index": 0,
                "entity": "Occurrence",
                "name": "Part:1",
                "occurrences_added": [{"full_path": "Part:1", "component": "Part", "after": I}],
            },
            {"index": 1, "entity": "Sketch", "name": "S", "parent_component": "Part"},
            {
                "index": 2,
                "entity": "ExtrudeFeature",
                "name": "E1",
                "parent_component": "Part",
                "bodies_after": [a, other],
            },
            # makes a helper body that later becomes a component of its own
            {
                "index": 3,
                "entity": "ExtrudeFeature",
                "name": "E2",
                "parent_component": "Part",
                "bodies_after": [a, helper, other],
            },
            {
                "index": 4,
                "entity": "Occurrence",
                "name": "Helper:1",
                "bodies_after": [a, dict(helper, component="Helper"), other],
            },
            # a joint of the root moves Part
            {
                "index": 5,
                "entity": "Joint",
                "name": "J",
                "parent_component": None,
                "occurrences_moved": [
                    {"full_path": "Part:1", "component": "Part", "before": I, "after": MOVED}
                ],
                "bodies_after": [a, other],
            },
            {
                "index": 6,
                "entity": "FilletFeature",
                "name": "F",
                "parent_component": "Part",
                "bodies_after": [body("A", "Part", 99.0), other],
            },
            {"index": 7, "entity": "Joint", "name": "J2", "parent_component": "Part"},
            {"index": 8, "entity": "ExtrudeFeature", "name": "E9", "parent_component": "Other"},
        ],
    }


class Split(unittest.TestCase):
    def test_plan_ranges_and_placement(self):
        recs = {r["component"]: r for r in plan(doc())}
        p = recs["Part"]
        self.assertEqual((p["first"], p["last"], p["placement"], p["placement_step"]), (1, 6, "Part:1", 0))
        self.assertIn("Other", recs)

    def test_part_timeline(self):
        d = doc()
        rec = next(r for r in plan(d) if r["component"] == "Part")
        out, info = part_timeline(d, rec)
        idx = [s["index"] for s in out["timeline"]]
        # placement record, own steps, the root's move; E2 only made the helper: dropped
        self.assertEqual(idx, [0, 1, 2, 5, 6])
        self.assertEqual(info["steps_dropped"], [3])
        self.assertEqual(info["bodies_handed_off"], [{"body": "H", "step": 4, "to": "Helper"}])
        move = out["timeline"][3]
        self.assertEqual(move["entity"], "Joint")
        self.assertEqual(move["occurrences_moved"][0]["full_path"], "Part:1")
        for s in out["timeline"]:
            for b in s.get("bodies_after") or []:
                self.assertEqual(b["component"], "Part")
        self.assertEqual(out["final_state"]["volume_mm3"], 99.0)
        self.assertEqual(info["placement_end"][0][3], 10.0)  # cm -> mm

    def test_body_leaving_after_other_changes_is_removed(self):
        d = doc()
        # E2 also changes A: it cannot be dropped, the helper is removed where it leaves
        d["timeline"][3]["bodies_after"][0] = body("A", "Part", 120.0)
        rec = next(r for r in plan(d) if r["component"] == "Part")
        out, info = part_timeline(d, rec)
        kinds = [(s["index"], s["entity"]) for s in out["timeline"]]
        self.assertIn((4, "RemoveFeature"), kinds)
        self.assertEqual(info["steps_dropped"], [])


if __name__ == "__main__":
    unittest.main()

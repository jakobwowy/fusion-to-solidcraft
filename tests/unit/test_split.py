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


def box_doc():
    """A box component makes two boards in one extrude; each becomes a component of its own."""
    b1, b2 = body("Floor", "Box", 10.0), body("Lid", "Box", 10.0)
    return {
        "name": "Asm",
        "timeline": [
            {"index": 0, "entity": "Occurrence", "name": "Box:1",
             "occurrences_added": [{"full_path": "Box:1", "component": "Box", "after": I}]},
            {"index": 1, "entity": "Sketch", "name": "Section", "parent_component": "Box", "bodies_after": []},
            {"index": 2, "entity": "ExtrudeFeature", "name": "E", "parent_component": "Box",
             "profiles": [{"sketch": "Section"}], "bodies_after": [b1, b2]},
            {"index": 3, "entity": "Occurrence", "name": "Lid:1",
             "occurrences_added": [{"full_path": "Lid:1", "component": "Lid", "after": I}],
             "bodies_after": [b1, dict(b2, component="Lid")]},
            {"index": 4, "entity": "Occurrence", "name": "Floor:1",
             "occurrences_added": [{"full_path": "Floor:1", "component": "Floor", "after": I}],
             "bodies_after": [dict(b1, component="Floor"), dict(b2, component="Lid")]},
            {"index": 5, "entity": "Sketch", "name": "Holes", "parent_component": "Floor",
             "bodies_after": [dict(b1, component="Floor"), dict(b2, component="Lid")]},
            {"index": 6, "entity": "ExtrudeFeature", "name": "Cut", "parent_component": "Floor",
             "bodies_after": [body("Floor", "Floor", 9.0), dict(b2, component="Lid")]},
        ],
    }


class Arrivals(unittest.TestCase):
    def test_board_takes_the_extrude_that_made_it(self):
        d = box_doc()
        rec = next(r for r in plan(d) if r["component"] == "Floor")
        out, info = part_timeline(d, rec)
        kinds = [(s["index"], s["entity"]) for s in out["timeline"]]
        self.assertEqual(
            kinds,
            [(0, "JointOrigin"), (1, "Sketch"), (2, "ExtrudeFeature"), (4, "RemoveFeature"), (5, "Sketch"),
             (6, "ExtrudeFeature")],
        )
        arr = info["arrivals"][0]
        self.assertEqual((arr["from"], arr["from_body"], arr["siblings"]), ("Box", "Floor", ["Lid"]))
        made = out["timeline"][2]["bodies_after"]
        self.assertEqual(sorted(b["name"] for b in made), ["Floor", "Lid"])
        self.assertTrue(all(b["component"] == "Floor" for b in made))
        self.assertEqual([b["name"] for b in out["timeline"][3]["bodies_after"]], ["Floor"])
        self.assertEqual(out["final_state"]["volume_mm3"], 9.0)


if __name__ == "__main__":
    unittest.main()

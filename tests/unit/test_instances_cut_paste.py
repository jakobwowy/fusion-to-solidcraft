# SPDX-License-Identifier: Apache-2.0
"""MFT-CNC run, 15 Dec: further placements of a component, cut and paste, joint origins, and
two components that each have a "Skizze1"."""

import unittest

from f2s.errors import Skip
from f2s.translate.bodies import emit_cut_paste
from f2s.translate.joint import emit_joint
from f2s.translate.registry import HANDLERS
from f2s.translate.sketch import target_profiles
from f2s.translate.structure import emit_occurrence
from f2s.verify.match import Names

I = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def body(name, comp, x0, vol=100.0):
    return {
        "name": name,
        "component": comp,
        "solid": True,
        "bbox_mm": [[x0, 0.0, 0.0], [x0 + 10.0, 10.0, 10.0]],
        "volume_mm3": vol,
    }


def names(mapping, pairs):
    n = Names(mapping)
    n.pairs = pairs
    n.matched = sum(1 for p in pairs if p)
    return n


class Instances(unittest.TestCase):
    def test_second_placement_is_a_copy_of_its_twin(self):
        plate = body("Körper1", "TopPlate", 500.0, 9000.0)
        neg = body("LanglochNegativ", "LangLochEinsatzNegative", 0.0)
        ctx = {
            "fusion_bodies": [plate, neg],
            "names": names({"Körper1": "Body1", "LanglochNegativ": "Body2"}, [["Body1"], ["Body2"]]),
            "components": {"LangLochEinsatzNegative"},
        }
        step = {
            "component": "LangLochEinsatzNegative",
            "referenced": False,
            "bodies_after": [plate, neg, dict(neg)],
        }
        out = []
        rec = emit_occurrence(step, out, ctx)
        self.assertEqual(rec["bodies_copied"], 1)
        self.assertEqual(out[0]["command"], "solid.move")
        self.assertEqual(out[0]["params"]["bodies"], ["Body2"])
        self.assertTrue(out[0]["params"]["copy"])
        self.assertEqual(out[0]["params"]["matrix"], I)

    def test_placement_elsewhere_is_a_moved_copy(self):
        neg = body("Körper1", "BenchDogNegativ", -60.0)
        shifted = body("Körper1", "BenchDogNegativ", 40.0)  # 100 mm along x
        ctx = {
            "fusion_bodies": [neg],
            "names": names({"Körper1": "Body3"}, [["Body3"]]),
            "placements": {"BenchDogNegativ:1": ("BenchDogNegativ", I)},
        }
        step = {
            "component": "BenchDogNegativ",
            "referenced": False,
            "bodies_after": [neg, shifted],
            "occurrences_added": [
                {
                    "full_path": "BenchDogNegativ:2",
                    "component": "BenchDogNegativ",
                    "after": [1.0, 0, 0, 10.0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0],
                }
            ],
        }
        out = []
        emit_occurrence(step, out, ctx)
        self.assertEqual(out[0]["params"]["bodies"], ["Body3"])
        self.assertAlmostEqual(out[0]["params"]["matrix"][3], 100.0)

    def test_new_body_without_twin_has_no_recipe(self):
        neg = body("LanglochNegativ", "LangLochEinsatzNegative", 0.0)
        ctx = {"fusion_bodies": [neg], "names": names({"LanglochNegativ": "Body2"}, [["Body2"]])}
        step = {
            "component": "FixierRing",
            "referenced": False,
            "bodies_after": [neg, body("Ring", "FixierRing", 50.0)],
        }
        with self.assertRaises(Skip):
            emit_occurrence(step, [], ctx)

    def test_joint_resolves_namesakes_by_position(self):
        # two bodies of one name, each paired with its own rebuilt body
        a = body("LanglochNegativ", "LangLochEinsatzNegative", 0.0)
        b = body("LanglochNegativ", "LangLochEinsatzNegative", 0.0)
        ctx = {
            "schema": 30,
            "fusion_bodies": [a, b],
            "names": names({"LanglochNegativ": "Body3"}, [["Body2"], ["Body3"]]),
        }
        moved_b = dict(b, bbox_mm=[[40.0, 0.0, 0.0], [50.0, 10.0, 10.0]])
        step = {
            "bodies_after": [a, moved_b],
            "occurrences_moved": [
                {
                    "full_path": "LangLochEinsatzNegative:1",
                    "component": "LangLochEinsatzNegative",
                    "linked": False,
                    "before": I,
                    "after": [1.0, 0, 0, 4.0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0],
                }
            ],
        }
        # both carry the same name, so the box test cannot tell them apart: both are moved by
        # name lookup; by position each finds its own rebuilt body
        out = []
        emit_joint(step, out, ctx)
        self.assertEqual(sorted(out[0]["params"]["bodies"]), ["Body2", "Body3"])


class CutPaste(unittest.TestCase):
    def test_same_bodies_need_no_command(self):
        a = body("Oben", "Schrank", 0.0)
        ctx = {"fusion_bodies": [a]}
        out = []
        rec = emit_cut_paste({"bodies_after": [dict(a, component="Anderer")]}, out, ctx)
        self.assertEqual(out, [])
        self.assertTrue(rec["component_change"])

    def test_changed_bodies_are_not_hidden(self):
        a = body("Oben", "Schrank", 0.0)
        with self.assertRaises(Skip):
            emit_cut_paste({"bodies_after": [body("Oben", "Schrank", 5.0)]}, [], {"fusion_bodies": [a]})


class Registry(unittest.TestCase):
    def test_snapshot_without_motion_is_carried(self):
        self.assertEqual(HANDLERS["Snapshot"]({}, [], {"schema": 30}), {"carried": True})

    def test_snapshot_moves_like_a_joint(self):
        b = body("Oberteil", "Oberteil", 0.0)
        ctx = {"schema": 30, "fusion_bodies": [b], "names": names({"Oberteil": "Body1"}, [["Body1"]])}
        moved = dict(b, bbox_mm=[[0.0, 0.0, -25.0], [10.0, 10.0, -15.0]])
        step = {
            "bodies_after": [moved],
            "occurrences_moved": [
                {
                    "full_path": "BenchDog:1+Oberteil:1",
                    "component": "Oberteil",
                    "before": I,
                    "after": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, -2.5, 0, 0, 0, 1.0],
                }
            ],
        }
        out = []
        self.assertEqual(HANDLERS["Snapshot"](step, out, ctx), {"moved": 1})
        self.assertEqual(out[0]["params"]["bodies"], ["Body1"])

    def test_joint_origin_is_carried(self):
        self.assertEqual(HANDLERS["JointOrigin"]({}, [], {}), {"carried": True})


class ProfileCache(unittest.TestCase):
    def test_cache_follows_the_translated_sketch(self):
        # no CLI: nothing is built, but each Skizze1 gets its own cache entry
        ctx = {"sc_sketch": {"Skizze1": "Skizze1"}, "sketch_cmds": {"Skizze1": [{"command": "a"}]}}
        target_profiles("Skizze1", ctx)
        ctx["sc_sketch"]["Skizze1"] = "Skizze1 (2)"
        target_profiles("Skizze1", ctx)
        self.assertEqual(len(ctx["target_profiles"]), 2)


if __name__ == "__main__":
    unittest.main()

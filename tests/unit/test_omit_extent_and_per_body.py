# SPDX-License-Identifier: Apache-2.0
"""17 Dec: a left-out cosmetic feature that moves a body's box, and edges of a feature over two
bodies whose boxes overlap."""

import threading
import unittest

from f2s.pipeline import _match_inheriting, _omit_cosmetic
from f2s.state import omit_extent, omit_extent_tol, omit_offset
from f2s.translate.edges import _per_body
from f2s.verify.match import match_bodies, strict

KERNEL = "error: step 9 (solid.chamfer): SMLib chamfer: operation: SMLib's result is not a closed solid"


def fbody(vol, hi_x=10.0, faces=6):
    return {
        "name": "Körper1",
        "solid": True,
        "volume_mm3": vol,
        "faces": faces,
        "bbox_mm": [[0, 0, 0], [hi_x, 10, 10]],
    }


class OmitMovesTheBox(unittest.TestCase):
    def setUp(self):
        tid = threading.get_ident()
        omit_offset[tid], omit_extent[tid] = {}, {}
        built = [
            {
                "name": "Body1",
                "volume_mm3": 1000.0,
                "faces": 6,
                "bbox": {"min": [0, 0, 0], "max": [10, 10, 10]},
            }
        ]
        self.ctx = {"fusion_bodies": [fbody(1000.0)], "built": built}
        self.ctx["names"] = match_bodies(self.ctx["fusion_bodies"], built)[0]

    def tearDown(self):
        tid = threading.get_ident()
        omit_offset.pop(tid, None)
        omit_extent.pop(tid, None)

    def test_chamfer_on_an_outer_edge_takes_off_extent(self):
        # a 0.5 mm chamfer on the outermost edge: Fusion's box is 0.354 mm shorter in x
        step = {"bodies_after": [fbody(995.0, hi_x=9.646, faces=7)]}
        rec = {"status": "build-failed", "reason": KERNEL}
        cmds = [{"command": "solid.chamfer", "params": {"edges": [[10, 5, 10]], "distance": "0.5 mm"}}]
        self.assertTrue(_omit_cosmetic(step, cmds, self.ctx, rec))
        self.assertEqual(rec["status"], "omitted")
        after = step["bodies_after"]
        self.assertTrue(match_bodies(after, self.ctx["built"])[1])
        with strict():
            self.assertFalse(match_bodies(after, self.ctx["built"])[1])


class EdgesOfTwoOverlappingBodies(unittest.TestCase):
    def test_the_faces_the_feature_made_decide(self):
        # two halves of a split along x = y: each box holds most of the other
        a = {"name": "A", "bbox_mm": [[-14, -10, 0], [10, 14, 8]]}
        b = {"name": "B", "bbox_mm": [[-10, -14, 0], [14, 10, 8]]}
        step = {
            "x": {
                "body_count": 2,
                "bodies": [a, b],
                "faces": [
                    {"body": "A", "bbox_mm": [[-13, 0.3, 2.5], [-0.3, 13, 3]]},
                    {"body": "B", "bbox_mm": [[-7, -14, 2.5], [0.3, -6.7, 3]]},
                ],
            }
        }
        ctx = {"fusion_bodies": [a, b], "names": {"A": "Body2 (1)", "B": "Body2"}, "groups": {}}
        on_a, on_b, unclear = [-7.07, 7.07, 3.0], [-3.5, -10.6, 3.0], [9.0, 9.0, 8.0]
        got = dict(_per_body(step, ctx, [on_a, on_b, unclear]))
        self.assertEqual(got["Body2 (1)"], [on_a, unclear])
        self.assertEqual(got["Body2"], [on_b, unclear])


class CopyInheritsTheOmission(unittest.TestCase):
    def setUp(self):
        tid = threading.get_ident()
        omit_offset[tid] = {"Body1": 5.0}
        omit_extent[tid] = {"Body1": ([0, 0, 0], [-0.354, 0, 0])}
        omit_extent_tol[tid] = {}

    def tearDown(self):
        tid = threading.get_ident()
        for d in (omit_offset, omit_extent, omit_extent_tol):
            d.pop(tid, None)

    def test_mirrored_copy_pairs(self):
        src = {"name": "Body1", "volume_mm3": 1000.0, "faces": 6, "bbox": {"min": [0, 0, 0], "max": [10, 10, 10]}}
        copy = {"name": "Body2", "volume_mm3": 1000.0, "faces": 6, "bbox": {"min": [-10, 0, 0], "max": [0, 10, 10]}}
        fusion = [
            {"name": "A", "volume_mm3": 995.0, "faces": 7, "bbox_mm": [[0, 0, 0], [9.646, 10, 10]]},
            {"name": "B", "volume_mm3": 995.0, "faces": 7, "bbox_mm": [[-9.646, 0, 0], [0, 10, 10]]},
        ]
        rec = {}
        names, ok, _ = _match_inheriting(fusion, [src, copy], {"built_before": [src]}, rec)
        self.assertTrue(ok)
        self.assertEqual(rec["omissions_inherited"], 1)
        with strict():
            self.assertFalse(match_bodies(fusion, [src, copy])[1])


if __name__ == "__main__":
    unittest.main()

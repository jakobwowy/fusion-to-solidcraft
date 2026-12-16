# SPDX-License-Identifier: Apache-2.0
"""Cosmetic fillets and chamfers the kernel cannot build are left out instead of frozen."""

import threading
import unittest

from f2s.pipeline import _omit_cosmetic
from f2s.state import omit_offset
from f2s.verify.match import match_bodies, strict


def fbody(vol, faces=6):
    return {"name": "Körper1", "solid": True, "volume_mm3": vol, "faces": faces,
            "bbox_mm": [[0, 0, 0], [10, 10, 10]]}


def built(vol):
    return {"name": "Body1", "volume_mm3": vol, "faces": 6, "bbox": {"min": [0, 0, 0], "max": [10, 10, 10]}}


KERNEL = "error: step 9 (solid.chamfer): not supported yet: the chamfer is larger than the faces beside its edges allow"
EDGE = "error: step 9 (solid.chamfer): invalid parameters: [1, 0, 0] is equally near 2 edges"


class OmitCosmetic(unittest.TestCase):
    def setUp(self):
        omit_offset[threading.get_ident()] = {}
        self.ctx = {"fusion_bodies": [fbody(1000.0)], "built": [built(1000.0)]}
        self.ctx["names"] = match_bodies(self.ctx["fusion_bodies"], self.ctx["built"])[0]

    def tearDown(self):
        omit_offset.pop(threading.get_ident(), None)

    def run_step(self, vol_after, reason):
        step = {"bodies_after": [fbody(vol_after, faces=7)]}
        rec = {"status": "build-failed", "reason": reason}
        cmds = [{"command": "solid.chamfer", "params": {"edges": [[1, 0, 0]], "distance": "1 mm"}}]
        return _omit_cosmetic(step, cmds, self.ctx, rec), rec

    def test_small_kernel_failure_is_left_out_and_allowed_for(self):
        ok, rec = self.run_step(995.0, KERNEL)
        self.assertTrue(ok)
        self.assertEqual(rec["status"], "omitted")
        self.assertEqual(rec["omitted"]["bodies"][0]["volume_mm3"], -5.0)
        after = [fbody(995.0, faces=7)]
        self.assertTrue(match_bodies(after, self.ctx["built"])[1])
        with strict():
            self.assertFalse(match_bodies(after, self.ctx["built"])[1])

    def test_large_change_is_not_left_out(self):
        ok, rec = self.run_step(900.0, KERNEL)
        self.assertFalse(ok)
        self.assertEqual(rec["status"], "build-failed")

    def test_edge_pick_only_after_an_omission_on_the_same_body(self):
        ok, _ = self.run_step(995.0, EDGE)
        self.assertFalse(ok)
        self.assertTrue(self.run_step(995.0, KERNEL)[0])
        self.ctx["fusion_bodies"] = [fbody(995.0, faces=7)]
        ok, rec = self.run_step(990.0, EDGE)
        self.assertTrue(ok)
        self.assertTrue(rec["omitted_after_omission"])


if __name__ == "__main__":
    unittest.main()

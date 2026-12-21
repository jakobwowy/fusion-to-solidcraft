# SPDX-License-Identifier: Apache-2.0
"""21 Dec: a fillet or chamfer with several edge sets keeps the sets that build (KabelClip Fase3)."""

import threading
import unittest

import f2s.pipeline as P
from f2s.report import open_steps
from f2s.state import omit_offset


def _cmd(d, pt):
    return {"command": "solid.chamfer", "params": {"distance": d, "edges": [pt]}}


class EdgeSetsApart(unittest.TestCase):
    def setUp(self):
        self._lockstep = P.lockstep

    def tearDown(self):
        P.lockstep = self._lockstep

    def test_refused_set_is_told_apart(self):
        bad = _cmd("9 mm", [1, 1, 1])
        P.lockstep = lambda cli, cmds: (None, "refused") if bad in cmds else ([], None)
        base = [{"command": "solid.extrude", "params": {}}]
        good1, good2 = _cmd("1 mm", [0, 0, 0]), _cmd("2 mm", [2, 2, 2])
        kept, failed = P._edge_sets_apart("cli", base + [good1, bad, good2], 1)
        self.assertEqual(kept, [good1, good2])
        self.assertEqual(failed, [bad])

    def test_single_set_is_not_split(self):
        P.lockstep = lambda cli, cmds: self.fail("no build expected")
        one = _cmd("1 mm", [0, 0, 0])
        self.assertEqual(P._edge_sets_apart("cli", [one], 0), ([], [one]))


class KeepPartial(unittest.TestCase):
    def setUp(self):
        self._lockstep, self._match = P.lockstep, P.match_bodies
        omit_offset[threading.get_ident()] = {"Body1": 91.0}

    def tearDown(self):
        P.lockstep, P.match_bodies = self._lockstep, self._match
        omit_offset.pop(threading.get_ident(), None)

    def _rec(self):
        return {"omitted": {"bodies": [{"fusion": "Körper1", "rebuilt": "Body1", "volume_mm3": -91.0}]}}

    def test_kept_sets_shrink_the_allowance(self):
        P.lockstep = lambda cli, cmds: ([{"name": "Body1", "volume_mm3": 910.0}], None)
        P.match_bodies = lambda fusion, built: ({"Körper1": "Body1"}, True, {})
        ctx = {"built": [{"name": "Body1", "volume_mm3": 1000.0}]}
        cmds, rec, kept = [], self._rec(), [_cmd("3 mm", [0, 0, 0])]
        ok = P._keep_partial(kept, cmds, ctx, "cli", rec, {"bodies_after": []})
        self.assertTrue(ok)
        self.assertEqual(cmds, kept)
        self.assertAlmostEqual(omit_offset[threading.get_ident()]["Body1"], 1.0)
        self.assertEqual(rec["omitted"]["edge_sets_kept"], 1)

    def test_no_pairing_leaves_everything_as_it_was(self):
        P.lockstep = lambda cli, cmds: ([{"name": "Body1", "volume_mm3": 910.0}], None)
        P.match_bodies = lambda fusion, built: ({}, False, {})
        ctx = {"built": [{"name": "Body1", "volume_mm3": 1000.0}]}
        cmds, rec = [], self._rec()
        self.assertFalse(
            P._keep_partial([_cmd("3 mm", [0, 0, 0])], cmds, ctx, "cli", rec, {"bodies_after": []})
        )
        self.assertEqual(cmds, [])
        self.assertEqual(omit_offset[threading.get_ident()]["Body1"], 91.0)
        self.assertNotIn("edge_sets_kept", rec["omitted"])


class Report(unittest.TestCase):
    def test_partly_left_out_is_reported_as_such(self):
        step = {
            "index": 15,
            "name": "Fase3",
            "entity": "ChamferFeature",
            "status": "omitted",
            "omitted_because": "larger than the faces beside its edges allow",
            "omitted": {"commands": [_cmd("1 mm", [0, 0, 0])], "edge_sets_kept": 1},
        }
        got = open_steps({"steps": [step]})[0]["outcome"]
        self.assertIn("1 of 2 edge sets built", got)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.twins import twin_commands, twin_copies
from f2s.verify.match import Names

BOX = [[-67.4, -17.4, -15.0], [67.4, 17.4, -10.0]]
SHIFT = [[32.6, -17.4, -15.0], [167.4, 17.4, -10.0]]  # the same box 100 mm along x
I = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
X10 = [1.0, 0, 0, 10.0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]  # 10 cm along x


def body(bb):
    return {"name": "Körper1 [Bohrvorlage]", "component": "Bohrvorlage", "bbox_mm": bb}


def names(pairs):
    n = Names()
    n.pairs = pairs
    return n


STEP = {"x": {"bodies": [{"name": "Körper1 [Bohrvorlage]", "component": "Bohrvorlage"}]}}


class Twins(unittest.TestCase):
    def test_new_body_in_place_is_copied(self):
        # the feature made the body in both placements (same place); the rebuild in one
        got = twin_copies(STEP, [body(BOX), body(BOX)], [{"name": "Body7"}], names([["Body7"], None]), {})
        self.assertEqual(len(got), 1)
        stale, src, mat = got[0]
        self.assertEqual((stale, src), ([], "Body7"))
        self.assertEqual(mat[3], 0.0)

    def test_changed_twin_is_replaced_by_a_moved_copy(self):
        ctx = {
            "placements": {"A:1+Bohrvorlage:1": ("Bohrvorlage", I), "A:2+Bohrvorlage:1": ("Bohrvorlage", X10)},
            "fusion_bodies": [body(BOX), body(SHIFT)],
            "names": names([["Body7"], ["Body8"]]),
        }
        built = [{"name": "Body7"}, {"name": "Body8"}]
        got = twin_copies(STEP, [body(BOX), body(SHIFT)], built, names([["Body7"], None]), ctx)
        self.assertEqual(len(got), 1)
        stale, src, mat = got[0]
        self.assertEqual((stale, src), (["Body8"], "Body7"))
        self.assertAlmostEqual(mat[3], 100.0)
        cmds = twin_commands(got)
        self.assertEqual(cmds[0], {"command": "body.rename", "params": {"body": "Body8", "name": "stale twin #0"}})
        self.assertEqual(cmds[1], {"command": "solid.remove", "params": {"bodies": ["stale twin #0"]}})
        self.assertTrue(cmds[2]["params"]["copy"])

    def test_twin_out_of_reach_of_every_placement_gives_nothing(self):
        far = [[1000.0, 0, 0], [1001.0, 1, 1]]
        got = twin_copies(STEP, [body(BOX), body(far)], [{"name": "Body7"}], names([["Body7"], None]), {})
        self.assertEqual(got, [])


if __name__ == "__main__":
    unittest.main()

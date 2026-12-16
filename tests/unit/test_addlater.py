# SPDX-License-Identifier: Apache-2.0
"""Helpers of the pass that adds left-out cosmetic features at the end (f2s.addlater)."""

import unittest

from f2s.addlater import _edges_alone, _fit_bodies, _smaller

CHAMFER = {"command": "solid.chamfer", "params": {"distance": "0.5 mm", "edges": [[0, 0, 1], [1, 0, 1]], "body": "B"}}


class AddLater(unittest.TestCase):
    def test_smaller_takes_the_size_the_kernel_names(self):
        err = "not supported yet: the chamfer is larger than the faces beside its edges allow; the largest distance that fits is 0.3627 mm"
        got = _smaller(CHAMFER, err)
        self.assertEqual(got["params"]["distance"], "0.3554 mm")
        self.assertEqual(CHAMFER["params"]["distance"], "0.5 mm")  # the original is left alone

    def test_smaller_needs_a_size_in_the_message(self):
        self.assertIsNone(_smaller(CHAMFER, "SMLib chamfer: the blend failed"))

    def test_two_distance_chamfer_is_not_shrunk(self):
        c = {"command": "solid.chamfer", "params": {"distance": "1 mm", "distance2": "2 mm", "edges": [[0, 0, 0]]}}
        self.assertIsNone(_smaller(c, "the largest distance that fits is 0.5 mm"))

    def test_edges_alone(self):
        got = _edges_alone(CHAMFER)
        self.assertEqual([c["params"]["edges"] for c in got], [[[0, 0, 1]], [[1, 0, 1]]])

    def test_body_that_is_gone_is_dropped(self):
        self.assertNotIn("body", _fit_bodies([CHAMFER], {"Other": 1.0})[0]["params"])
        self.assertEqual(_fit_bodies([CHAMFER], {"B": 1.0})[0]["params"]["body"], "B")


if __name__ == "__main__":
    unittest.main()

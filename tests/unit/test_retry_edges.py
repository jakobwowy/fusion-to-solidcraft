# SPDX-License-Identifier: Apache-2.0
"""Dropping the edge the engine calls smooth before a fillet or chamfer is retried."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from f2s.pipeline import _drop_smooth_edge  # noqa: E402

ERR = "error: step 2 (solid.chamfer): invalid input: the edge at (78.997, 64.000, 9.898) is smooth: its faces meet"


def chamfer(*edges):
    return {"command": "solid.chamfer", "params": {"edges": [list(e) for e in edges], "distance": "1 mm"}}


class DropSmooth(unittest.TestCase):
    def test_the_named_edge_goes(self):
        cmds = [{"command": "sketch.create"}, chamfer((78.996572029, 64.0, 9.898278505), (0, 0, 0))]
        got = _drop_smooth_edge(cmds, 1, ERR)
        self.assertEqual(got, [chamfer((0, 0, 0))])
        self.assertEqual(cmds[1]["params"]["edges"][0][0], 78.996572029)  # input untouched

    def test_a_command_left_without_edges_goes(self):
        got = _drop_smooth_edge([chamfer((78.997, 64.0, 9.898)), chamfer((1, 1, 1))], 0, ERR)
        self.assertEqual(got, [chamfer((1, 1, 1))])

    def test_other_errors_are_left_alone(self):
        self.assertIsNone(_drop_smooth_edge([chamfer((0, 0, 0))], 0, "SMLib chamfer: the blend failed"))

    def test_edge_not_in_the_call(self):
        self.assertIsNone(_drop_smooth_edge([chamfer((0, 0, 0))], 0, ERR))


if __name__ == "__main__":
    unittest.main()

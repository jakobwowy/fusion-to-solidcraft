# SPDX-License-Identifier: Apache-2.0
"""19 Dec: a shell names its body, so a face pick on a touching neighbour cannot win (TubberFilterBox)."""

import unittest

from f2s.translate.edges import emit_shell


def step():
    return {
        "thickness": {"expression": "2 mm", "value_mm": 2.0},
        "x": {
            "body_count": 1,
            "face_count": 1,
            "bodies": [{"name": "K2", "component": "box", "bbox_mm": [[-10, -10, 0], [10, 10, 20]]}],
            "faces": [{"bbox_mm": [[-8, -8, 0], [8, 8, 18]]}],
        },
    }


class ShellBody(unittest.TestCase):
    def test_body_named(self):
        out = []
        ctx = {"fusion_bodies": [{"name": "K1"}, {"name": "K2"}], "names": {"K2": "Body3"}}
        emit_shell(step(), out, ctx)
        p = out[-1]["params"]
        self.assertEqual(p["faces"], [[0.0, 0.0, 0.0]])
        self.assertEqual(p["body"], "Body3")


if __name__ == "__main__":
    unittest.main()

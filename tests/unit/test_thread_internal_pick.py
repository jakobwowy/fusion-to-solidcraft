# SPDX-License-Identifier: Apache-2.0
"""19 Dec: a modelled internal thread is read after the cut; its points are pulled onto the hole
a hole feature drilled on that axis, and face records find their component-named body (Black Ice)."""

import unittest

from f2s.translate.thread import emit_thread

HOLE = {
    "index": 5,
    "entity": "HoleFeature",
    "x": {
        "props": {
            "holeDiameter": {"_": "parameter", "expression": "4.00 mm"},
            "direction": {"_": "vector", "v": [0.0, -1.0, 0.0]},
            "holePositionDefinition": {"sketchPoints": {"items": [{"world": [33.5, 29.3, 14.0]}]}},
        }
    },
}

THREAD = {
    "index": 6,
    "entity": "ThreadFeature",
    "x": {
        "props": {
            "isModeled": True,
            "threadInfo": {"threadDesignation": "M4x0.7", "threadType": "ISO Metric profile", "isInternal": True},
        },
        "bodies": [{"name": "K1 [Rad]"}],
        "faces": [
            {
                "surface": {"type": "Cylinder", "origin": [33.5, 30.66, 14.0], "axis": [0, -1, 0], "radius_mm": 2.05475},
                "point": [33.5 + 2.05475, 21.7, 14.0],
                "body": "K1",
            }
        ],
    },
}


class InternalPick(unittest.TestCase):
    def test_point_on_drilled_hole(self):
        out = []
        emit_thread(THREAD, out, {"timeline": [HOLE, THREAD], "names": {"K1 [Rad]": "Body1"}})
        p = out[-1]["params"]
        self.assertAlmostEqual(p["face"][0], 35.5)
        self.assertTrue(p["modeled"])


if __name__ == "__main__":
    unittest.main()

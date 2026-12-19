# SPDX-License-Identifier: Apache-2.0
"""19 Dec: Fusion threads as solid.thread (Linsenschraube Thread2, Black Ice Gewinde1)."""

import unittest

from f2s.errors import Skip
from f2s.translate.thread import _designation, emit_thread


def step(modeled=False, faces=True):
    cyl = {"surface": {"type": "Cylinder"}, "point": [0.0, 1.4635, -4.05], "body": "Körper1"}
    return {
        "thread": {"length": {"value_mm": 7.0}, "offset": {"value_mm": 0.0}},
        "x": {
            "props": {
                "isFullLength": False,
                "isModeled": modeled,
                "isRightHanded": True,
                "threadInfo": {"threadDesignation": "M3x0.5", "threadType": "ANSI Metric M Profile"},
            },
            "faces": [cyl] if faces else [{"surface": {"type": "Plane"}, "point": [0, 0, 0], "body": "Körper1"}],
        },
    }


class Thread(unittest.TestCase):
    def test_cosmetic_metric(self):
        out = []
        emit_thread(step(), out, {"names": {"Körper1": "Body1"}})
        p = out[0]["params"]
        self.assertEqual(out[0]["command"], "solid.thread")
        self.assertEqual(p["designation"], "M3x0.5")
        self.assertEqual(p["series"], "iso_metric_coarse")
        self.assertEqual(p["length"], "7.0 mm")
        self.assertNotIn("modeled", p)

    def test_bsp_designation(self):
        self.assertEqual(_designation({"threadDesignation": "G 1/4-19", "threadType": "BSP Pipe Threads"}), "G 1/4")

    def test_modeled_without_cylinder_faces(self):
        with self.assertRaises(Skip):
            emit_thread(step(modeled=True, faces=False), [], {"names": {"Körper1": "Body1"}})


if __name__ == "__main__":
    unittest.main()

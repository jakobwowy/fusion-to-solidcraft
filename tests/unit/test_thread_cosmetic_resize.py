# SPDX-License-Identifier: Apache-2.0
"""19 Dec: Fusion's cosmetic metric thread sets the shaft to the class's major diameter (Linsenschraube M3)."""

import unittest

from f2s.translate.thread import emit_thread


def step():
    face = {
        "surface": {"type": "Cylinder", "origin": [0, 0, -4], "axis": [0, 0, -1], "radius_mm": 1.4635},
        "point": [0, 1.4635, -4.05],
        "body": "K1",
        "bbox_mm": [[-1.4635, -1.4635, -8.0], [1.4635, 1.4635, -0.1]],
    }
    return {
        "x": {
            "props": {
                "isModeled": False,
                "isFullLength": True,
                "threadInfo": {
                    "threadDesignation": "M3x0.5",
                    "threadType": "ANSI Metric M Profile",
                    "threadSize": "3.0",
                    "isInternal": False,
                },
            },
            "faces": [face],
        },
        "bodies_after": [{"name": "K1", "volume_mm3": 77.931}],
    }


class CosmeticResize(unittest.TestCase):
    def test_face_moved_to_major_diameter(self):
        out = []
        ctx = {"fusion_bodies": [{"name": "K1", "volume_mm3": 80.65}], "names": {"K1": "Body1"}}
        emit_thread(step(), out, ctx)
        self.assertEqual(out[0]["command"], "solid.offset_face")
        self.assertEqual(out[0]["params"]["distance"], "-0.0365 mm")
        self.assertAlmostEqual(out[0]["params"]["faces"][0][1], 1.5)
        self.assertEqual(out[1]["command"], "solid.thread")

    def test_no_resize_when_volume_disagrees(self):
        out = []
        ctx = {"fusion_bodies": [{"name": "K1", "volume_mm3": 78.0}], "names": {"K1": "Body1"}}
        emit_thread(step(), out, ctx)
        self.assertEqual([c["command"] for c in out], ["solid.thread"])


if __name__ == "__main__":
    unittest.main()

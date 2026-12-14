# SPDX-License-Identifier: Apache-2.0
"""Geometry helpers: vectors, frames, planes, picks. No SolidCraft needed."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from f2s.geometry.frames import PLANE_FRAMES, _same_frame, frame_normal, plane_frame, to_world  # noqa: E402
from f2s.geometry.picks import range_along_axis  # noqa: E402
from f2s.geometry.planes import offset_along, parallel  # noqa: E402
from f2s.geometry.vec import cross, dot, norm, sub  # noqa: E402

# Fusion's sketch transform on XZ in a Z-up design (row-major, translation in cm): x = -Z, y = -X.
FUSION_ZUP_XZ = [-0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]


class Vectors(unittest.TestCase):
    def test_basics(self):
        self.assertEqual(dot([1, 2, 3], [4, 5, 6]), 32)
        self.assertEqual(cross([1, 0, 0], [0, 1, 0]), [0, 0, 1])
        self.assertEqual(norm([3, 4, 0]), 5.0)
        self.assertEqual(sub([5, 5, 5], [1, 2, 3]), [4, 3, 2])


class Frames(unittest.TestCase):
    def test_solidcraft_origin_planes(self):
        # measured with solidcraft-cli 0.44.1: sketch y on XZ runs along -Z, so the normal is +Y
        self.assertEqual(frame_normal(PLANE_FRAMES["XY"]), [0, 0, 1])
        self.assertEqual(frame_normal(PLANE_FRAMES["XZ"]), [0, 1, 0])
        self.assertEqual(frame_normal(PLANE_FRAMES["YZ"]), [1, 0, 0])

    def test_plane_frame_from_fusion_transform(self):
        f = plane_frame({"transform": FUSION_ZUP_XZ})
        self.assertEqual(f["x_dir"], [-0.0, 0.0, -1.0])
        self.assertEqual(f["y_dir"], [-1.0, 0.0, 0.0])
        self.assertEqual(frame_normal(f), [0.0, 1.0, 0.0])
        # same plane, other axes than SolidCraft's XZ: the sketch must carry its own frame
        self.assertFalse(_same_frame(f, PLANE_FRAMES["XZ"]))

    def test_plane_frame_translation_is_cm(self):
        t = [1.0, 0.0, 0.0, 1.5, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 2.0, 0.0, 0.0, 0.0, 1.0]
        self.assertEqual(plane_frame({"transform": t})["origin"], [15.0, 0.0, 20.0])

    def test_plane_frame_rejects_degenerate(self):
        self.assertIsNone(plane_frame({}))
        self.assertIsNone(plane_frame({"transform": [0.0] * 16}))

    def test_to_world(self):
        f = plane_frame({"transform": FUSION_ZUP_XZ})
        # sketch (10, 1) on Fusion's Z-up XZ: x = -Z, y = -X
        self.assertEqual(to_world(f, [10.0, 1.0]), [-1.0, 0.0, -10.0])


class Planes(unittest.TestCase):
    def test_parallel(self):
        self.assertTrue(parallel([0, 0, 1], [0, 0, 5]))
        self.assertTrue(parallel([0, 0, 1], [0, 0, -1]))  # antiparallel counts
        self.assertFalse(parallel([0, 0, 1], [0, 0.01, 1]))
        self.assertFalse(parallel([0, 0, 0], [0, 0, 1]))

    def test_offset_along(self):
        # a face at y = -3 seen from the XZ plane (normal +Y): 3 mm against the normal
        self.assertEqual(offset_along([5, -3, 7], [0, 0, 0], [0, 1, 0]), -3.0)
        self.assertEqual(offset_along([0, 0, 12], [0, 0, 2], [0, 0, 2]), 10.0)  # normal not unit


class Picks(unittest.TestCase):
    def test_range_along_axis(self):
        # a hole drilled along -Y from y = 0: its cylinder face runs from y = 0 down to y = -4
        boxes = [[[-2.5, -4.0, 30.8], [2.5, 0.0, 35.9]]]
        self.assertEqual(range_along_axis([0, 0, 33.35], [0, -1, 0], 1, boxes), (0.0, 4.0))

    def test_range_spans_several_boxes(self):
        boxes = [[[0, 0, 0], [1, 1, 2]], [[0, 0, 5], [1, 1, 8]]]
        self.assertEqual(range_along_axis([0, 0, 0], [0, 0, 1], 2, boxes), (0, 8))

    def test_range_empty(self):
        self.assertIsNone(range_along_axis([0, 0, 0], [0, 0, 1], 2, []))


if __name__ == "__main__":
    unittest.main()

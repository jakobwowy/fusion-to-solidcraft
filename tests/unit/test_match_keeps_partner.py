# SPDX-License-Identifier: Apache-2.0
"""19 Dec: two alike bodies in one place keep the partners of the step before (Kabeldurchführung)."""

import unittest

from f2s.verify.match import match_bodies

BOX = [[0, 0, 0], [10, 10, 10]]


def fusion():
    return [
        {"name": "Basic", "bbox_mm": BOX, "volume_mm3": 1000.0},
        {"name": "Copy", "bbox_mm": BOX, "volume_mm3": 1000.0},
    ]


def built():
    box = {"min": BOX[0], "max": BOX[1]}
    return [{"name": "B2", "bbox": box, "volume_mm3": 1000.0}, {"name": "B1", "bbox": box, "volume_mm3": 1000.0}]


class KeepsPartner(unittest.TestCase):
    def test_without_prev_first_fit(self):
        names, _, _ = match_bodies(fusion(), built())
        self.assertEqual(names["Basic"], "B2")

    def test_prev_wins(self):
        names, _, _ = match_bodies(fusion(), built(), prev={"Basic": "B1", "Copy": "B2"})
        self.assertEqual(names["Basic"], "B1")
        self.assertEqual(names["Copy"], "B2")


if __name__ == "__main__":
    unittest.main()

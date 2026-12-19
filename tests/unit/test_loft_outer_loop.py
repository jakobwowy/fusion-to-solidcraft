# SPDX-License-Identifier: Apache-2.0
"""19 Dec: a loft section's ring profile is lofted by its outer loop, as in Fusion (TubberFilterBox)."""

import unittest
from unittest import mock

from f2s.translate import loft


class LoftOuterLoop(unittest.TestCase):
    def test_regions_in_the_hole_are_added(self):
        found = [
            {"index": 1, "curves": ["b1", "b2"], "holes": [["c1", "c2"]]},
            {"index": 2, "curves": ["c1", "c2"], "holes": []},
            {"index": 3, "curves": ["a1", "a2"], "holes": [["b1", "b2"]]},
        ]
        with mock.patch.object(loft, "target_profiles", return_value=found):
            self.assertEqual(loft._fill_holes([3], "Skizze1", {}), [3, 1, 2])

    def test_profile_without_hole_stays(self):
        found = [{"index": 0, "curves": ["a1"], "holes": []}]
        with mock.patch.object(loft, "target_profiles", return_value=found):
            self.assertEqual(loft._fill_holes([0], "Skizze1", {}), [0])


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.translate.sketch import _merged_regions


class MergedRegions(unittest.TestCase):
    # BandschleifKantenSchleifHalterElu Extrusion1: Fusion's 702.0 + 27.4 mm2 are SolidCraft's 729.4
    found = [
        {"index": 0, "area_mm2": 729.3776, "centroid_sketch": [119.6336, 22.2921]},
        {"index": 1, "area_mm2": 89.304, "centroid_sketch": [121.2479, 40.4368]},
    ]

    def left(self, *profs):
        return [({"sketch": "Skizze3"}, a, c, self.found) for a, c in profs]

    def test_two_fusion_profiles_are_one_region(self):
        got = _merged_regions(self.left((702.002, [119.922, 21.503]), (27.382, [112.25, 42.51])), set())
        self.assertEqual(got, [0])

    def test_no_union_gives_none(self):
        self.assertIsNone(_merged_regions(self.left((702.002, [119.922, 21.503]), (50.0, [112.25, 42.51])), set()))


if __name__ == "__main__":
    unittest.main()

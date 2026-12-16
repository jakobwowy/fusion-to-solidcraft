# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.verify.match import match_bodies

BOX = [[-244.0, -34.5, -18.0], [244.0, 34.5, 0.0]]


def built(name, vol):
    return {"name": name, "bbox": {"min": BOX[0], "max": BOX[1]}, "volume_mm3": vol, "faces": 20}


class BestFit(unittest.TestCase):
    def test_bodies_in_one_place_pair_by_volume(self):
        # MFT-Table: two drawer fronts in the same place, 0.39 % apart in volume
        fusion = [
            {"name": "A", "bbox_mm": BOX, "volume_mm3": 531975.8, "faces": 20},
            {"name": "B", "bbox_mm": BOX, "volume_mm3": 529906.1, "faces": 20},
        ]
        names, ok, _ = match_bodies(fusion, [built("Body1", 529906.1), built("Body2", 531975.8)])
        self.assertTrue(ok)
        self.assertEqual(names["A"], "Body2")
        self.assertEqual(names["B"], "Body1")


if __name__ == "__main__":
    unittest.main()

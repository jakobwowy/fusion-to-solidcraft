# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.verify.match import match_bodies

BOX = [[0.0, 0.0, 0.0], [10.0, 10.0, 2.0]]
SOLID = {
    "name": "Body1",
    "bbox": {"min": BOX[0], "max": BOX[1]},
    "volume_mm3": 200.0,
    "faces": 6,
    "closed": True,
}
SHEET = {
    "name": "Body2",
    "bbox": {"min": BOX[0], "max": [1.0, 1.0, 0.0]},
    "volume_mm3": None,
    "faces": 1,
    "closed": False,
}


class OpenBodies(unittest.TestCase):
    def test_sheet_left_out_when_fusion_lists_solids_only(self):
        # MFT-CNC_CNC-Steuerung: the linked BTT HDMI5 brings three sheets the step check never lists
        fusion = [{"name": "A", "bbox_mm": BOX, "volume_mm3": 200.0, "faces": 6}]
        _names, ok, _ = match_bodies(fusion, [SOLID, SHEET])
        self.assertTrue(ok)

    def test_sheet_kept_when_fusion_lists_surfaces(self):
        fusion = [
            {"name": "A", "bbox_mm": BOX, "volume_mm3": 200.0, "faces": 6},
            {"name": "S", "solid": False, "bbox_mm": [BOX[0], [1.0, 1.0, 0.0]], "faces": 1},
        ]
        _names, ok, _ = match_bodies(fusion, [SOLID])
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()

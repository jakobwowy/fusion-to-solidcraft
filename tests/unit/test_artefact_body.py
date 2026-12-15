# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.verify.match import match_bodies


def fusion(name, vol, solid=True):
    return {
        "name": name,
        "volume_mm3": vol,
        "solid": solid,
        "faces": 4,
        "bbox_mm": [[0, 0, 0], [30, 0.01, 1]],
    }


BUILT = [{"name": "Body1", "volume_mm3": 100.0, "faces": 6, "bbox": {"min": [0, 0, 0], "max": [10, 10, 1]}}]
BIG = {"name": "Körper1", "volume_mm3": 100.0, "solid": True, "faces": 6, "bbox_mm": [[0, 0, 0], [10, 10, 1]]}


class ArtefactBody(unittest.TestCase):
    def test_tiny_fusion_body_counts_as_artefact(self):
        names, ok, _ = match_bodies([fusion("Körper3", 0.0064), BIG], BUILT)
        self.assertTrue(ok)
        self.assertEqual(names.artefacts, ["Körper3"])

    def test_real_small_body_still_missing(self):
        _, ok, _ = match_bodies([fusion("Stift", 0.5), BIG], BUILT)
        self.assertFalse(ok)

    def test_surface_body_is_no_artefact(self):
        _, ok, _ = match_bodies([fusion("Fläche", 0.0, solid=False), BIG], BUILT)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()

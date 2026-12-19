# SPDX-License-Identifier: Apache-2.0
"""19 Dec: a body pattern tried again as a pattern of the features that built the body
(AbsaugungMotorUndFilterEinheit C-Anordnung1: copies of a filleted loft at 45 deg could not be
measured)."""

import unittest

from f2s.pipeline import _note_body_features
from f2s.translate.patterns import as_feature_pattern


def body(name, vol):
    return {"name": name, "volume_mm3": vol, "bbox": {"min": [0, 0, 0], "max": [1, 1, vol]}}


class FeaturePatternFallback(unittest.TestCase):
    def setUp(self):
        self.ctx = {}
        _note_body_features([], [body("Body4", 10)], ["Extrude7"], self.ctx)
        _note_body_features([body("Body4", 10)], [body("Body4", 10), body("Body5", 5)], ["Loft1"], self.ctx)
        _note_body_features(
            [body("Body4", 10), body("Body5", 5)], [body("Body4", 10), body("Body5", 4)], ["Fillet3"], self.ctx
        )

    def test_features_of_the_patterned_body(self):
        cmd = {"command": "solid.pattern.circular", "params": {"bodies": ["Body5"], "axis": "Z", "count": 8}}
        alt = as_feature_pattern([cmd], self.ctx)
        self.assertEqual(alt[0]["params"]["features"], ["Loft1", "Fillet3"])
        self.assertNotIn("bodies", alt[0]["params"])
        self.assertEqual(alt[0]["params"]["count"], 8)

    def test_not_when_a_feature_also_changed_another_body(self):
        _note_body_features(
            [body("Body4", 10), body("Body5", 4)], [body("Body4", 9), body("Body5", 3)], ["Cut1"], self.ctx
        )
        cmd = {"command": "solid.pattern.circular", "params": {"bodies": ["Body5"]}}
        self.assertIsNone(as_feature_pattern([cmd], self.ctx))


if __name__ == "__main__":
    unittest.main()

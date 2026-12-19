# SPDX-License-Identifier: Apache-2.0
"""19 Dec: a symmetric extrude with isFullLength off gives each side's distance (65mmSpindel)."""

import unittest

from f2s.translate.extrude import _emit_extrude_one


def step(full):
    return {
        "extent_type": "2",
        "distance": {"expression": "-9.00 mm", "value_mm": -9.0},
        "operation": "0",
        "x": {"props": {"extentOne": {"type": "SymmetricExtentDefinition", "isFullLength": full}}},
    }


class SymmetricPerSide(unittest.TestCase):
    def params(self, full):
        out = []
        st = step(full)
        st["profile_faces"] = [{"point": [0, 0, 0], "body": "B"}]
        _emit_extrude_one(st, out, {"names": {}})
        return out[-1]["params"]

    def test_per_side(self):
        p = self.params(False)
        self.assertEqual(p["direction"], "symmetric")
        self.assertEqual(p["convention"], "legacy_per_side")
        self.assertEqual(p["distance"], "9.00 mm")

    def test_full_length_stays_total(self):
        p = self.params(True)
        self.assertNotIn("convention", p)


if __name__ == "__main__":
    unittest.main()

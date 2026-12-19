# SPDX-License-Identifier: Apache-2.0
"""19 Dec: Fusion's To Object offset runs past the object when negative, SolidCraft's when positive."""

import unittest

from f2s.translate.extrude import _past


class ToOffsetSign(unittest.TestCase):
    def test_sign_turns_over(self):
        self.assertEqual(_past("-0.5 mm"), "0.5 mm")
        self.assertEqual(_past("2 mm"), "-(2 mm)")
        self.assertEqual(_past("a - 1 mm"), "-(a - 1 mm)")


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.translate.sketch import sketch_name


class SketchNameTest(unittest.TestCase):
    def test_fusion_name_is_kept(self):
        self.assertEqual(sketch_name("brim", {}), "brim")

    def test_duplicates_get_a_number(self):
        ctx = {}
        self.assertEqual(
            [sketch_name("Skizze1", ctx) for _ in range(3)], ["Skizze1", "Skizze1 (2)", "Skizze1 (3)"]
        )

    def test_engine_style_name_never_meets_an_imported_sketch(self):
        # STEP imports bring sketches the engine numbers Sketch1, Sketch2, ...
        self.assertEqual(sketch_name("Sketch5", {}), "Sketch5 (Fusion)")

    def test_missing_name(self):
        self.assertEqual(sketch_name(None, {}), "Sketch")


if __name__ == "__main__":
    unittest.main()

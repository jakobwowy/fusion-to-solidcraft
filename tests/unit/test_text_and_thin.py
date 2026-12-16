# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.errors import Skip
from f2s.translate.sketch import text_outline
from f2s.verify.match import match_bodies


class TextByWords(unittest.TestCase):
    def test_token_mismatch_found_by_words(self):
        ctx = {
            "sketch_recs": {"S": {"texts": [{"token": "A", "text": "50", "outline": [
                {"type": "Line3D", "start": [0, 0, 0], "end": [1, 0, 0]}]}]}},
            "plane_specs": {"S": "XY"},
        }
        out = []
        text_outline({"sketch": "S", "text_token": "B", "text": "50"}, {}, ctx, out)
        self.assertEqual(out[0]["command"], "sketch.create")
        self.assertEqual(out[1]["command"], "sketch.line")

    def test_ambiguous_words_stay_unfound(self):
        t = {"text": "5", "outline": [{"type": "Line3D", "start": [0, 0, 0], "end": [1, 0, 0]}]}
        ctx = {"sketch_recs": {"S": {"texts": [dict(t, token="A"), dict(t, token="C")]}}, "plane_specs": {"S": "XY"}}
        with self.assertRaises(Skip):
            text_outline({"sketch": "S", "text_token": "B", "text": "5"}, {}, ctx, [])


class ThinBody(unittest.TestCase):
    def test_thin_digit_pairs_within_a_micron_of_surface(self):
        bb = [[25.355, 1.002, 0.0], [30.063, 8.012, 0.2]]
        fusion = [{"name": "Körper1", "bbox_mm": bb, "volume_mm3": 2.813, "area_mm2": 33.0, "faces": 18}]
        built = [{"name": "Body3", "bbox": {"min": bb[0], "max": bb[1]}, "volume_mm3": 2.836, "faces": 18}]
        _, ok, _ = match_bodies(fusion, built)
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()


class NativeText(unittest.TestCase):
    TEXT = {"token": "A", "text": "50", "font": "Helvetica", "height_mm": 7.0, "height_expression": "w - 3 mm",
            "style": 0, "bbox_mm": [[19.937, 1.002, 0.0], [30.063, 8.012, 0.0]]}

    def ctx(self, probe):
        import json

        from f2s.translate.sketch import _text_params

        key = json.dumps(_text_params(self.TEXT), sort_keys=True)
        return {"sketch_recs": {"S": {"texts": [self.TEXT]}}, "plane_specs": {"S": "XY"}, "text_probe": {key: probe}}

    def test_letters_moved_onto_fusions_box(self):
        from f2s.translate.sketch import text_native

        ctx, out = self.ctx([[0.3, -0.18], [10.43, 6.83]]), []
        text_native({"sketch": "S", "text_token": "A", "text": "50"}, {}, ctx, out)
        p = out[1]["params"]
        self.assertEqual(out[1]["command"], "sketch.text")
        self.assertEqual(p["height"], "w - 3 mm")
        self.assertAlmostEqual(p["at"][0], 19.637)
        self.assertAlmostEqual(p["at"][1], 1.182)
        self.assertTrue(ctx["text_native"])

    def test_letters_of_another_size_are_refused(self):
        from f2s.translate.sketch import text_native

        with self.assertRaises(Skip):
            text_native({"sketch": "S", "text_token": "A", "text": "50"}, {}, self.ctx([[0, 0], [12.0, 7.0]]), [])

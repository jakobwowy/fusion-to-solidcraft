# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.errors import Skip
from f2s.translate.splitface import emit_split_face


def step(items, extended=False):
    return {
        "entity": "SplitFaceFeature",
        "face_points": [[0, 1, 2]],
        "x": {
            "props": {"isSplittingToolExtended": extended},
            "inputs": {"splittingTool": {"_": "list", "count": len(items), "items": items}},
        },
    }


def curve(sketch="Crown"):
    return {"_": "sketch_entity", "type": "SketchLine", "token": "t", "sketch": sketch}


CTX = {"sketches": {"Crown"}, "sc_sketch": {"Crown": "Crown"}, "drawn_curves": {"Crown": ["l1", "l2", "l3"]}}


class SplitFace(unittest.TestCase):
    def test_sketch_tool_not_extended_cuts_along_its_loops(self):
        out = []
        rec = emit_split_face(step([curve(), curve()]), out, dict(CTX))
        self.assertEqual(out[0]["command"], "solid.split_face")
        self.assertEqual(out[0]["params"], {"faces": [[0, 1, 2]], "sketch": "Crown", "loops": True})
        self.assertEqual(rec, {"extra_curves": 1})

    def test_extended_tool_has_no_loops(self):
        out = []
        emit_split_face(step([curve(), curve(), curve()], extended=True), out, dict(CTX))
        self.assertNotIn("loops", out[0]["params"])

    def test_tool_from_two_sketches_is_not_translated(self):
        with self.assertRaises(Skip):
            emit_split_face(step([curve(), curve("Other")]), [], dict(CTX))

    def test_untranslated_sketch(self):
        with self.assertRaises(Skip):
            emit_split_face(step([curve("Missing")]), [], dict(CTX))


if __name__ == "__main__":
    unittest.main()

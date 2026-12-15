# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.errors import Skip
from f2s.translate.edges import emit_delete_faces


def step(points, comp="Root"):
    return {
        "entity": "DeleteFaceFeature",
        "name": "Fläche löschen1",
        "parent_component": comp,
        "x": {"faces": [{"point": p} for p in points]},
    }


class DeleteFaces(unittest.TestCase):
    def test_points_of_the_deleted_faces(self):
        out = []
        rec = emit_delete_faces(step([[0, 1, 2], [3, 4, 5]]), out, {})
        self.assertEqual(out[0]["command"], "face.delete")
        self.assertEqual(
            out[0]["params"], {"faces": [[0, 1, 2], [3, 4, 5]], "heal": True, "name": "Fläche löschen1"}
        )
        self.assertEqual(rec, {"faces": 2})

    def test_placed_component_moves_the_points(self):
        # placed 10 mm along x (Fusion's translation is in cm)
        m = [1, 0, 0, 1.0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        ctx = {"placements": {"Part:1": ("Part", m)}}
        out = []
        emit_delete_faces(step([[0, 1, 2]], comp="Part"), out, ctx)
        self.assertEqual(out[0]["params"]["faces"], [[10.0, 1.0, 2.0]])

    def test_no_points_is_not_translated(self):
        with self.assertRaises(Skip):
            emit_delete_faces(step([]), [], {})


if __name__ == "__main__":
    unittest.main()

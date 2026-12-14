# SPDX-License-Identifier: Apache-2.0
import json
import os
import tempfile
import unittest

from f2s import config
from f2s.errors import Skip
from f2s.translate.structure import emit_occurrence


def step(name, transform=None, path="hub/proj/Part"):
    return {
        "entity": "Occurrence",
        "name": name,
        "full_path": name,
        "component": "Part",
        "referenced": True,
        "link": {"path": path, "id": "urn:x", "version": 2},
        "transform": transform or [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
        "bodies_after": [{"name": "Body1", "solid": True}],
    }


class LinkedOccurrence(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "hub", "proj"))
        open(os.path.join(self.root, "hub", "proj", "Part.sc"), "w").close()
        with open(os.path.join(self.root, "hub", "proj", "Part.coverage.json"), "w") as fh:
            json.dump({"final_bodies_match": True}, fh)
        self.old = config.LINKED_ROOT
        config.LINKED_ROOT = self.root

    def tearDown(self):
        config.LINKED_ROOT = self.old

    def test_insert_and_place(self):
        out, ctx = [], {"fusion_bodies": []}
        rec = emit_occurrence(step("Part:1", [1, 0, 0, 1.5, 0, 0, -1, 2, 0, 1, 0, -3, 0, 0, 0, 1]), out, ctx)
        self.assertEqual(rec["occurrence"], "Part:1")
        self.assertEqual(out[0]["command"], "component.insert_design")
        self.assertTrue(out[0]["params"]["path"].endswith("Part.sc"))
        self.assertEqual(out[1]["params"]["to_matrix"], [[1, 0, 0, 15.0], [0, 0, -1, 20.0], [0, 1, 0, -30.0]])

    def test_second_placement_reuses_the_link(self):
        out, ctx = [], {"fusion_bodies": []}
        emit_occurrence(step("Part:1"), out, ctx)
        rec = emit_occurrence(step("Part:2"), out, ctx)
        self.assertEqual(rec["occurrence"], "Part:2")
        self.assertTrue(out[-1]["params"].get("reuse"))
        self.assertEqual(len(out), 2)  # identity placements need no move

    def test_same_placement_twice_is_carried(self):
        out, ctx = [], {"fusion_bodies": []}
        emit_occurrence(step("Part:1"), out, ctx)
        self.assertEqual(emit_occurrence(step("Part:1"), out, ctx), {"carried": True})

    def test_without_the_linked_translation_it_stays_untranslated(self):
        with self.assertRaises(Skip):
            emit_occurrence(step("Part:1", path="hub/proj/Missing"), [], {"fusion_bodies": []})


if __name__ == "__main__":
    unittest.main()


class LinkedOccurrenceRules(LinkedOccurrence):
    def test_wrong_translation_falls_back_to_exact_geometry(self):
        base = os.path.join(self.root, "hub", "proj", "Part")
        with open(base + ".coverage.json", "w") as fh:
            json.dump({"final_bodies_match": False, "geometry_sc": {"matches": True}}, fh)
        open(base + ".geometry.sc", "w").close()
        out, ctx = [], {"fusion_bodies": []}
        rec = emit_occurrence(step("Part:1"), out, ctx)
        self.assertEqual(rec["linked_file"], "geometry")
        self.assertTrue(out[0]["params"]["path"].endswith("Part.geometry.sc"))

    def test_no_place_no_link(self):
        s = step("Part:1")
        del s["transform"]
        with self.assertRaises(Skip):
            emit_occurrence(s, [], {"fusion_bodies": []})

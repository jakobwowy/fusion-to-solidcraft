# SPDX-License-Identifier: Apache-2.0
import json
import os
import tempfile
import unittest

from f2s.pipeline import fusion_repair_first


def finding(**kw):
    base = {"id": "x", "name": "D", "faults": [], "out_of_date_links": [], "checked": "2026-12-16", "design_version": 4}
    base.update(kw)
    return base


class RepairFirst(unittest.TestCase):
    def side(self, h):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "D.timeline.json")
        open(p, "w").write("{}")
        with open(os.path.join(d, "D.health.json"), "w") as fh:
            json.dump(h, fh)
        return p

    def test_error_holds_back(self):
        p = self.side(finding(faults=[{"index": 7, "name": "Fillet2", "state": "ErrorFeatureHealthState", "message": "Kante 1 fehlt"}]))
        self.assertEqual(fusion_repair_first(p, {"version": 4})["faults"][0]["name"], "Fillet2")

    def test_stale_link_holds_back(self):
        p = self.side(finding(out_of_date_links=[{"name": "IGM-Zyklon", "version": 1}]))
        self.assertTrue(fusion_repair_first(p, {"version": 4}))

    def test_suppressed_is_no_fault(self):
        p = self.side(finding(faults=[{"index": 2, "name": "B", "state": "SuppressedFeatureHealthState"}]))
        self.assertIsNone(fusion_repair_first(p, {"version": 4}))

    def test_finding_for_another_version_does_not_count(self):
        p = self.side(finding(design_version=3, out_of_date_links=[{"name": "L", "version": 1}]))
        self.assertIsNone(fusion_repair_first(p, {"version": 4}))

    def test_unchecked_design_goes_through(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "E.timeline.json")
        open(p, "w").write("{}")
        self.assertIsNone(fusion_repair_first(p, {"version": 1}))


if __name__ == "__main__":
    unittest.main()

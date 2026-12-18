"""Build order of linked designs: a design is built after every design it links."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from f2s.cli import link_levels  # noqa: E402
from f2s.translate.structure import _links_designs  # noqa: E402


class LinkLevels(unittest.TestCase):
    def test_nested_links_come_deepest_first(self):
        # table links pod, pod links screw: screw, then pod, then table.
        with tempfile.TemporaryDirectory() as root:
            specs = {"table": ["pod"], "pod": ["screw"], "screw": [], "other": []}
            files = []
            for name, links in specs.items():
                f = os.path.join(root, name + ".timeline.json")
                steps = [{"link": {"path": t}} for t in links]
                with open(f, "w", encoding="utf-8") as fh:
                    json.dump({"timeline": steps}, fh)
                files.append(f)
            groups = link_levels(files, root)
            names = [[os.path.basename(files[i]).split(".")[0] for i in g] for g in groups]
            self.assertEqual(names, [["screw"], ["pod"], ["table", "other"]])


class NestedLinks(unittest.TestCase):
    def test_design_that_links_designs_is_recognised(self):
        # VacuumPod links a screw: a second placement of it gets a copy, not SolidCraft's reuse.
        with tempfile.TemporaryDirectory() as d:
            pod, screw = os.path.join(d, "pod"), os.path.join(d, "screw")
            with open(pod + ".json", "w", encoding="utf-8") as fh:
                json.dump([{"command": "component.insert_design", "params": {"path": screw + ".sc"}}], fh)
            with open(screw + ".json", "w", encoding="utf-8") as fh:
                json.dump([{"command": "solid.box", "params": {}}], fh)
            self.assertTrue(_links_designs(pod + ".sc"))
            self.assertFalse(_links_designs(screw + ".sc"))
            self.assertFalse(_links_designs(os.path.join(d, "missing.sc")))


if __name__ == "__main__":
    unittest.main()

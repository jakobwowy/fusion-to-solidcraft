# SPDX-License-Identifier: Apache-2.0
import unittest
from unittest import mock

from f2s.translate import extrude, sweep


def fake_profiles(step, ctx):
    ctx["use_sketch"] = "Skizze4"
    return [0]


class SweepTargets(unittest.TestCase):
    # ToolsStorage Sweeping1: a cut along the plate's rim must not cut the nozzles over its corner
    def run_sweep(self, operation):
        step = {"operation": str(operation), "x": {"props": {"orientation": 1}}}
        out = []
        with mock.patch.object(sweep, "_path", return_value={"path_body": "Body3", "path_edges": [[0, 0, 0]]}), \
                mock.patch.object(sweep, "profiles_param", side_effect=fake_profiles), \
                mock.patch.object(extrude, "_targets", return_value=["Body3"]):
            sweep.emit_sweep(step, out, {})
        return out[0]["params"]

    def test_cut_gets_the_chosen_bodies(self):
        self.assertEqual(self.run_sweep(1).get("targets"), ["Body3"])

    def test_new_body_gets_none(self):
        self.assertNotIn("targets", self.run_sweep(3))


if __name__ == "__main__":
    unittest.main()

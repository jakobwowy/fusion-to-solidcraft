# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.remove import remove_commands
from f2s.translate import structure


class RemoveCommands(unittest.TestCase):
    def test_bodies_leave_under_names_of_their_own(self):
        got = remove_commands(["Körper1 (8)", "Body2"], "leftover at step 39")
        self.assertEqual(
            got,
            [
                {"command": "body.rename", "params": {"body": "Körper1 (8)", "name": "leftover at step 39 #0"}},
                {"command": "body.rename", "params": {"body": "Body2", "name": "leftover at step 39 #1"}},
                {"command": "solid.remove", "params": {"bodies": ["leftover at step 39 #0", "leftover at step 39 #1"]}},
            ],
        )

    def test_nothing_to_remove_gives_no_lines(self):
        self.assertEqual(remove_commands([], "x"), [])


class LinkedCopy(unittest.TestCase):
    def setUp(self):
        self._orig = structure.linked_sc
        structure.linked_sc = lambda link: ("/x/VacuumPod.geometry.sc", "geometry")

    def tearDown(self):
        structure.linked_sc = self._orig

    def step(self, n):
        m = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 5.0, 0, 0, 0, 1.0]
        return {"full_path": f"VacuumPod:{n}", "transform": m, "link": {"path": "Z/VacuumPod"}}

    def test_further_placement_reuses_the_component(self):
        ctx, out = {}, []
        structure._emit_linked(self.step(1), "VacuumPod", out, ctx)
        rec = structure._emit_linked(self.step(2), "VacuumPod", out, ctx)
        self.assertTrue(out[2]["params"].get("reuse"))
        self.assertEqual(rec["occurrence"], "VacuumPod:2")

    def test_emptied_component_gets_a_copy_of_its_own(self):
        # a Fusion state took bodies from the shared component (GriffFrässung, Starr 1)
        ctx, out = {}, []
        structure._emit_linked(self.step(1), "VacuumPod", out, ctx)
        ctx["linked_emptied"] = {"VacuumPod"}
        rec = structure._emit_linked(self.step(2), "VacuumPod", out, ctx)
        self.assertNotIn("reuse", out[2]["params"])
        self.assertEqual(out[2]["params"]["name"], "VacuumPod #2")
        self.assertEqual(rec["occurrence"], "VacuumPod #2:1")
        self.assertEqual(out[3]["params"]["occurrence"], "VacuumPod #2:1")


if __name__ == "__main__":
    unittest.main()

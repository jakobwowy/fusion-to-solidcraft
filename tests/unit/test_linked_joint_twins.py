# SPDX-License-Identifier: Apache-2.0
"""16 Dec (MFT-Table-SchulladenFrontenGriffFrässung): a joint that moved bodies inside a linked
design without a recorded placement move, and a hole into a component placed twice."""

import unittest

from f2s.errors import Skip
from f2s.translate.extrude import _targets
from f2s.translate.joint import emit_joint


class JointInsideLinkedDesign(unittest.TestCase):
    def test_no_recorded_move_but_bodies_changed_is_not_nothing(self):
        step = {"state_step": {"scope": "changed", "bodies": ["Körper1", "Körper1"], "frozen": True}}
        with self.assertRaises(Skip):
            emit_joint(step, [], {"schema": 30})

    def test_no_recorded_move_and_nothing_changed_holds(self):
        step = {"state_step": {"frozen": True, "unchanged": True}}
        self.assertEqual(emit_joint(step, [], {"schema": 30}), {"moved": 0})


class HoleIntoTwins(unittest.TestCase):
    FUSION = [
        {"name": "Körper1 [Schubladengriff Ausgefräst]", "component": "Schubladengriff Ausgefräst"},
        {"name": "Schubladenfront", "component": "Schubladengriff Ausgefräst (1)"},
        {"name": "Schubladenfront", "component": "Schubladengriff Ausgefräst (1)"},
    ]
    STEP = {"x": {"body_count": 1, "bodies": [{"name": "Schubladenfront", "component": "Schubladengriff Ausgefräst (1)"}]}}

    def ctx(self):
        class Names(dict):
            pairs = [["Body1"], ["Body2"], ["Body3"]]

        return {"fusion_bodies": self.FUSION, "names": Names({"Schubladenfront": "Body3"}), "groups": {}}

    def test_every_twin_is_a_target(self):
        self.assertEqual(_targets(self.STEP, self.ctx(), twins="all"), ["Body2", "Body3"])

    def test_without_twins_the_engine_decides(self):
        self.assertIsNone(_targets(self.STEP, self.ctx()))

    def test_twins_of_another_component_are_not_taken(self):
        ctx = self.ctx()
        ctx["fusion_bodies"] = self.FUSION[:2] + [{"name": "Schubladenfront", "component": "Other"}]
        self.assertIsNone(_targets(self.STEP, ctx, twins="all"))


if __name__ == "__main__":
    unittest.main()

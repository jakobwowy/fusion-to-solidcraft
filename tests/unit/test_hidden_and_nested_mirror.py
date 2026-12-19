# SPDX-License-Identifier: Apache-2.0
"""18 Dec: a placement Fusion switched off (Kabeldurchführung) keeps its bodies."""

import unittest

from f2s.pipeline import _with_hidden
from f2s.translate import structure as T


class Hidden(unittest.TestCase):
    def test_switched_off_placement_hides_its_body(self):
        before = [
            {"name": "A", "component": "X"},
            {"name": "Körper1", "component": "BasisKomponente"},
        ]
        solid = [{"name": "A", "component": "X"}]
        ctx = {"components": {"BasisKomponente"}, "names": {"Körper1": "Body1", "A": "Body2"}}
        out = []
        old = __import__("f2s.translate.context", fromlist=["rebuilt_of"]).rebuilt_of
        import f2s.translate.context as C

        C.rebuilt_of = lambda i, fusion, c: [c["names"][fusion[i]["name"]]]
        try:
            got = T._hidden_now({"visible": False}, "BasisKomponente", solid, before, out, ctx)
        finally:
            C.rebuilt_of = old
        self.assertEqual(got["hidden"], ["Body1"])
        self.assertEqual(out[0]["params"], {"visible": False, "items": ["Body1"]})
        self.assertEqual(len(_with_hidden(solid, ctx)), 2)

    def test_visible_placement_is_not_this_case(self):
        self.assertIsNone(T._hidden_now({"visible": True}, "X", [], [{"name": "A", "component": "X"}], [], {}))

    def test_later_empty_component_ignores_hidden_bodies(self):
        # 19 Dec (AbsaugungMotorUndFilterEinheit): after DummyFilterPlatte:1 was switched off,
        # every later new, empty component read as one arriving with -1 bodies.
        hidden = {"name": "Körper1", "component": "DummyFilterPlatte", "visible": False}
        listed = [{"name": "A", "component": "X"}]
        ctx = {"components": {"X", "DummyFilterPlatte"}, "hidden_in_fusion": [hidden]}
        ctx["fusion_bodies"] = _with_hidden(listed, ctx)
        step = {"component": "DichtungTubber", "referenced": False, "bodies_after": list(listed)}
        out = []
        T.emit_occurrence(step, out, ctx)
        self.assertEqual(out[-1]["command"], "component.create")
        self.assertEqual(out[-1]["params"]["name"], "DichtungTubber")


if __name__ == "__main__":
    unittest.main()

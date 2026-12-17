# SPDX-License-Identifier: Apache-2.0
"""17 Dec: sketch bounds with splines, earlier namesake sketches, a second side "To object" and
bodies a join takes in."""

import unittest

from f2s.translate import sketch as K
from f2s.translate.extrude import _consumed, _second_side_to_object


class Bounds(unittest.TestCase):
    def test_spline_samples_count(self):
        curves = [
            {"type": "line", "start": [0, 0], "end": [10, 0]},
            {"type": "control_spline", "samples": [[0, 0], [-25, 4], [10, 0]]},
        ]
        self.assertEqual(K.curve_bounds(curves), (-25, 0, 10, 4))


class OlderNamesake(unittest.TestCase):
    def test_earlier_sketch_of_the_same_name_is_tried(self):
        ctx = {}
        for sc in ("Skizze1", "Skizze1 (2)"):
            ctx["sc_sketch"] = {"Skizze1": sc}
            K.remember_version("Skizze1", ctx)
        seen = []

        def fake_match(profs, c):
            seen.append(c["sc_sketch"]["Skizze1"])
            return [3] if c["sc_sketch"]["Skizze1"] == "Skizze1" else None

        old = K.match_profiles
        K.match_profiles = fake_match
        try:
            got = K._match_in_older_namesake("Skizze1", [{"sketch": "Skizze1"}], [], ctx)
        finally:
            K.match_profiles = old
        self.assertEqual(got, [3])
        self.assertEqual(ctx["use_sketch"], "Skizze1")
        self.assertEqual(ctx["sketch_override"][1]["sc_sketch"], "Skizze1 (2)")
        K.use_version(*ctx["sketch_override"], ctx)
        self.assertEqual(ctx["sc_sketch"]["Skizze1"], "Skizze1 (2)")


def two_sided(first):
    face = {"face": {"point": [-5.4, 10.0, -4.5]}}
    return {
        "extent_type": "1",
        "extent_two_definition": "ToEntityExtentDefinition",
        "to_offset_two": {"expression": "0.00 mm"},
        "x": {"props": {"extentTwo": {"entity": face}}},
    }, dict(first)


class SecondSide(unittest.TestCase):
    def test_both_sides_to_an_object(self):
        step, params = two_sided({"to": [0, 0, 1.5]})
        _second_side_to_object(step, params)
        self.assertEqual(params["to2"], [-5.4, 10.0, -4.5])

    def test_zero_first_side_leaves_the_second_alone(self):
        step, params = two_sided({"distance": "0.00 mm"})
        _second_side_to_object(step, params)
        self.assertNotIn("distance", params)
        self.assertEqual(params["to"], [-5.4, 10.0, -4.5])


class Consumed(unittest.TestCase):
    def test_body_gone_after_the_join(self):
        step = {"bodies_after": [{"name": "Halter"}, {"name": "Körper1"}]}
        ctx = {
            "fusion_bodies": [{"name": "Halter"}, {"name": "Körper1"}, {"name": "Körper2"}],
            "names": {"Halter": "Body2", "Körper1": "Body1", "Körper2": "Body3"},
        }
        self.assertEqual(_consumed(step, ctx), ["Body3"])


if __name__ == "__main__":
    unittest.main()

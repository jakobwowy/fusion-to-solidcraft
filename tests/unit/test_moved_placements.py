# SPDX-License-Identifier: Apache-2.0
"""17 Dec: placements that moved or are placed several times (ParallelAnschlag,
SchubladenschrankHochEinReihig)."""

import unittest

from f2s.translate import sketch as K
from f2s.translate.bodies import _placed_origin_plane, _plane_fits
from f2s.translate.holes import _from_sketch_frame
from f2s.translate.joint import placement_events, settle_from_later

ROT = [0.0, 1.0, 0.0, 2.0, 1.0, 0.0, 0.0, -6.5, 0.0, 0.0, -1.0, 10.0, 0.0, 0.0, 0.0, 1.0]


def at(y_cm):
    return [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, y_cm, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


class SettleFromLater(unittest.TestCase):
    def timeline(self, between):
        return [
            {"occurrences_added": [{"full_path": "A:1+R:1", "after": at(-4.0)}]},
            {"occurrences_moved": [{"full_path": "A:1", "before": at(0), "after": at(-15)}]},
            {},
            between,
            {"occurrences_moved": [{"full_path": "A:1+R:1", "before": at(0.3), "after": at(-19)}]},
        ]

    def test_later_before_is_taken(self):
        tl = self.timeline({})
        places = {"A:1+R:1": ("R", at(-19.0))}
        settle_from_later(places, placement_events(tl), 2)
        self.assertEqual(places["A:1+R:1"][1], at(0.3))

    def test_a_move_of_the_parent_in_between_stops_it(self):
        tl = self.timeline({"occurrences_moved": [{"full_path": "A:1", "before": at(-15), "after": at(-3)}]})
        places = {"A:1+R:1": ("R", at(-19.0))}
        settle_from_later(places, placement_events(tl), 2)
        self.assertEqual(places["A:1+R:1"][1], at(-19.0))


class OwnComponentSketch(unittest.TestCase):
    def test_the_feature_gets_its_own_components_sketch(self):
        ctx = {}
        for comp, sc in (("Schraubenfixierung", "Skizze1 (10)"), ("FixierRing", "Skizze1 (11)")):
            ctx["sc_sketch"] = {"Skizze1": sc}
            K.remember_version("Skizze1", ctx, comp)
        back = K.own_component_sketches("Schraubenfixierung", ctx)
        self.assertEqual(ctx["sc_sketch"]["Skizze1"], "Skizze1 (10)")
        for nm, ver in back:
            K.use_version(nm, ver, ctx)
        self.assertEqual(ctx["sc_sketch"]["Skizze1"], "Skizze1 (11)")
        self.assertEqual(K.own_component_sketches("FixierRing", ctx), [])


class SeveralPlacements(unittest.TestCase):
    def test_first_placement_unless_one_is_at_the_origin(self):
        ctx = {"placements": {"H:1+C:1": ("C", at(-11.7)), "H:3+C:1": ("C", at(-65))}}
        self.assertAlmostEqual(K.component_placement("C", ctx)[1][3], -117.0)
        self.assertIsNone(K.placement_rows("C", ctx))
        ctx["placements"]["H:4+C:1"] = ("C", at(0))
        self.assertIsNone(K.component_placement("C", ctx))

    def test_points_move_only_where_they_then_lie_on_a_body(self):
        ctx = {
            "placements": {"H:1": ("H", at(-11.7))},
            "fusion_bodies": [{"name": "Rechts", "bbox_mm": [[0, 0, 0], [10, 10, 10]]}],
        }
        step = {"parent_component": "H"}
        self.assertEqual(K.placed_points([[5, 120, 5]], step, ctx), [[5, 3.0, 5]])
        self.assertEqual(K.placed_points([[5, 5, 5]], step, ctx), [[5, 5, 5]])

    def test_hole_on_the_edge_of_a_moved_body_moves_across(self):
        # 24 Dec (BohrerSortierer Bohrung1): drawer moved 7.5 mm in X and 3 mm in Z by a slider;
        # the recorded point lies on the side of the moved box, the moved one in its middle.
        moved = [1.0, 0.0, 0.0, 0.75, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.3, 0.0, 0.0, 0.0, 1.0]
        ctx = {
            "placements": {"Auszug:1": ("Auszug", moved)},
            "fusion_bodies": [{"name": "K1", "bbox_mm": [[-7.5, 0, 3], [7.5, 240, 28]]}],
        }
        step = {"parent_component": "Auszug"}
        self.assertEqual(K.placed_points([[-7.5, 0, 12.5]], step, ctx), [[-7.5, 0, 12.5]])
        self.assertEqual(
            K.placed_points([[-7.5, 0, 12.5]], step, ctx, direction=[0, 1, 0]), [[0.0, 0.0, 15.5]]
        )
        # a point already inside across the hole stays
        self.assertEqual(
            K.placed_points([[-2.0, 0, 12.5]], step, ctx, direction=[0, 1, 0]), [[-2.0, 0, 12.5]]
        )


class MirrorPlane(unittest.TestCase):
    def test_origin_plane_of_a_placed_component(self):
        ctx = {
            "placements": {"S:1": ("S", ROT)},
            "fusion_bodies": [{"name": "K3", "bbox_mm": [[6, -80, 75], [34, -60, 91]]}],
        }
        step = {
            "parent_component": "S",
            "bodies_after": [{"name": "K4", "bbox_mm": [[6, -80, 109], [34, -60, 125]]}],
        }
        raw = {"_": "construction_plane", "name": "XY", "origin": [0, 0, 129.6], "normal": [0, 1, 0]}
        placed = _placed_origin_plane(raw, step, ctx)
        self.assertEqual(placed["origin"], [20.0, -65.0, 100.0])
        self.assertEqual(placed["normal"], [0.0, 0.0, -1.0])
        self.assertTrue(_plane_fits(placed, ["K3"], step, ctx))
        self.assertFalse(_plane_fits({"origin": raw["origin"], "normal": raw["normal"]}, ["K3"], step, ctx))


class HoleDirection(unittest.TestCase):
    def test_direction_in_component_axes_is_turned(self):
        frame = {"origin": [20.0, -87.8, 100.0], "x_dir": [-1.0, 0.0, 0.0], "y_dir": [0.0, 0.0, -1.0]}
        ctx = {"placements": {"S:1": ("S", ROT)}, "frames": {"Skizze3": frame}}
        p = {
            "direction": {"_": "vector", "v": [1.0, 0.0, 0.0]},
            "holePositionDefinition": {
                "sketchPoints": {
                    "items": [{"at": [0.0, 18.0], "world": [20.0, -87.8, 82.0], "sketch": "Skizze3"}]
                }
            },
        }
        step = {"parent_component": "S", "bodies_after": [{"bbox_mm": [[4, -88, 75], [36, -65, 125]]}]}
        pts, d = _from_sketch_frame(step, p, [[20.0, -87.8, 82.0]], ctx)
        self.assertEqual(pts, [[20.0, -87.8, 82.0]])
        self.assertEqual(d, [0.0, 1.0, 0.0])


if __name__ == "__main__":
    unittest.main()

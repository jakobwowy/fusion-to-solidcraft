# SPDX-License-Identifier: Apache-2.0
"""Model accessors and the pure helpers of the translators. No SolidCraft needed."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from f2s.errors import Skip  # noqa: E402
from f2s.geometry.frames import PLANE_FRAMES  # noqa: E402
from f2s.model.values import (  # noqa: E402
    _is_zero,
    _mm,
    _unwrap,
    _x,
    expr,
    inp,
    op_of,
    order_parameters,
    prop,
)
from f2s.translate.extrude import _start_offset  # noqa: E402
from f2s.translate.holes import _hole_ends, _hole_positions  # noqa: E402


class Values(unittest.TestCase):
    def test_expr_prefers_the_expression(self):
        self.assertEqual(expr({"expression": "plate_t", "value_mm": 12.0}), "plate_t")
        self.assertEqual(expr({"value_mm": 12.5}), "12.5 mm")
        self.assertIsNone(expr(None))

    def test_operation(self):
        self.assertEqual(op_of({"operation": 0}), "join")
        self.assertEqual(op_of({"operation": "1"}), "cut")
        self.assertEqual(op_of({}), "auto")

    def test_is_zero(self):
        for e in ("0", "0.00 mm", "-0 mm", "", None):
            self.assertTrue(_is_zero(e), e)
        for e in ("0.5 mm", "plate_t", "3 mm"):
            self.assertFalse(_is_zero(e), e)

    def test_mm(self):
        self.assertEqual(_mm("5.1 mm"), 5.1)
        self.assertEqual(_mm("7"), 7.0)
        self.assertIsNone(_mm("obLochdurchmesser"))

    def test_unwrap(self):
        self.assertEqual(_unwrap({"_": "parameter", "expression": "5 mm"}), "5 mm")
        self.assertEqual(_unwrap({"_": "point", "mm": [1, 2, 3]}), [1, 2, 3])
        self.assertEqual(_unwrap({"_": "vector", "v": [0, 0, 1]}), [0, 0, 1])

    def test_parameters_in_dependency_order(self):
        ps = [{"name": "length", "expression": "cutOut * 2"}, {"name": "cutOut", "expression": "5 mm"}]
        self.assertEqual([p["name"] for p in order_parameters(ps)], ["cutOut", "length"])


class Accessors(unittest.TestCase):
    STEP = {
        "x": {
            "props": {"startExtent": {"entity": {"face": {"surface": {"type": "Plane"}}}}},
            "inputs": {"body": {"_": "body"}},
        }
    }

    def test_prop_and_inp(self):
        self.assertEqual(prop(self.STEP, "startExtent", "entity", "face", "surface", "type"), "Plane")
        self.assertEqual(inp(self.STEP, "body"), {"_": "body"})

    def test_missing_levels_give_none(self):
        self.assertIsNone(prop(self.STEP, "startExtent", "offset"))
        self.assertIsNone(prop(self.STEP, "startExtent", "entity", "face", "surface", "type", "deeper"))
        self.assertIsNone(prop({}, "anything"))
        self.assertIsNone(inp({"x": {}}, "body"))

    def test_x_without_feature_data_skips(self):
        with self.assertRaises(Skip):
            _x({})


def start_step(kind, face_origin=None, face_normal=None, offset="0.00 mm"):
    step = {
        "start_definition": kind,
        "start_offset": {"expression": offset},
        "profiles": [{"sketch": "Sketch1"}],
    }
    if face_origin:
        step["x"] = {
            "props": {
                "startExtent": {
                    "entity": {
                        "face": {"surface": {"type": "Plane", "origin": face_origin, "normal": face_normal}}
                    }
                }
            }
        }
    return step


class ExtrudeStart(unittest.TestCase):
    CTX = {"frames": {"Sketch1": PLANE_FRAMES["XZ"]}}  # normal +Y

    def test_on_the_sketch_plane(self):
        self.assertIsNone(_start_offset(start_step("ProfilePlaneStartDefinition"), self.CTX, True))
        self.assertIsNone(_start_offset({}, self.CTX, True))

    def test_from_a_face(self):
        s = start_step("FromEntityStartDefinition", [0.0, -3.0, 0.0], [0.0, 1.0, 0.0])
        self.assertEqual(_start_offset(s, self.CTX, True), "-3.0 mm")
        s = start_step("FromEntityStartDefinition", [0.0, -6.0, 0.0], [0.0, -1.0, 0.0])
        self.assertEqual(_start_offset(s, self.CTX, True), "-6.0 mm")  # face normal's sign is irrelevant

    def test_face_in_the_sketch_plane(self):
        s = start_step("FromEntityStartDefinition", [5.0, 0.0, 5.0], [0.0, 1.0, 0.0])
        self.assertIsNone(_start_offset(s, self.CTX, True))

    def test_honest_gaps(self):
        tilted = start_step("FromEntityStartDefinition", [0.0, -3.0, 0.0], [0.0, 1.0, 1.0])
        with self.assertRaises(Skip):
            _start_offset(tilted, self.CTX, True)
        own_offset = start_step("FromEntityStartDefinition", [0.0, -3.0, 0.0], [0.0, 1.0, 0.0], "2 mm")
        with self.assertRaises(Skip):
            _start_offset(own_offset, self.CTX, True)
        with self.assertRaises(Skip):  # the face itself was not recorded
            _start_offset(start_step("FromEntityStartDefinition"), self.CTX, True)


class Holes(unittest.TestCase):
    def test_every_sketch_point(self):
        items = [
            {"_": "sketch_point", "world": [0.0, 0.0, 33.35]},
            {"_": "sketch_point", "world": [33.35, 0.0, 0.0]},
        ]
        p = {
            "holePositionDefinition": {"sketchPoints": {"count": 2, "items": items}},
            "position": {"_": "point", "mm": [0.0, 0.0, 33.35]},
        }
        self.assertEqual(_hole_positions(p), [[0.0, 0.0, 33.35], [33.35, 0.0, 0.0]])

    def test_position_alone(self):
        self.assertEqual(
            _hole_positions({"position": {"_": "point", "mm": [1.0, 2.0, 3.0]}}), [[1.0, 2.0, 3.0]]
        )

    def test_more_points_than_recorded(self):
        p = {"holePositionDefinition": {"sketchPoints": {"count": 3, "items": [{"world": [0, 0, 0]}]}}}
        with self.assertRaises(Skip):
            _hole_positions(p)

    def test_ends_to_a_face(self):
        face = {
            "surface": {
                "type": "Cylinder",
                "origin": [0.0, -3.3, 33.35],
                "axis": [0.0, -1.0, 0.0],
                "radius_mm": 2.55,
            },
            "bbox_mm": [[-2.55, -4.0, 30.8], [2.55, 0.0, 35.9]],
        }
        ends = _hole_ends({"faces": [face]}, [[0.0, 0.0, 33.35]], "5.1 mm", [0.0, -1.0, 0.0])
        self.assertEqual(ends, [([0.0, 0.0, 33.35], [0.0, -4.0, 33.35])])

    def test_point_without_bore_is_left_out_when_fusion_drilled_nothing(self):
        # TopPlate Hole1: 289 points, 287 bores. A point is skipped only as Fusion is short.
        face = {
            "surface": {
                "type": "Cylinder",
                "origin": [0.0, -3.3, 33.35],
                "axis": [0.0, -1.0, 0.0],
                "radius_mm": 2.55,
            },
            "bbox_mm": [[-2.55, -4.0, 30.8], [2.55, 0.0, 35.9]],
        }
        pts = [[0.0, 0.0, 33.35], [50.0, 0.0, 33.35]]
        ends = _hole_ends({"faces": [face], "face_count": 1}, pts, "5.1 mm", [0.0, -1.0, 0.0])
        self.assertEqual(ends, [([0.0, 0.0, 33.35], [0.0, -4.0, 33.35]), None])
        with self.assertRaises(Skip):  # every bore recorded: a missing one is a gap in the data
            _hole_ends({"faces": [face], "face_count": 2}, pts, "5.1 mm", [0.0, -1.0, 0.0])

    def test_ends_need_a_matching_cylinder(self):
        with self.assertRaises(Skip):
            _hole_ends({"faces": []}, [[0.0, 0.0, 0.0]], "5.1 mm", [0.0, -1.0, 0.0])
        with self.assertRaises(Skip):  # an oblique hole has no box-measured length
            _hole_ends({"faces": []}, [[0.0, 0.0, 0.0]], "5.1 mm", [0.0, -1.0, 1.0])


if __name__ == "__main__":
    unittest.main()

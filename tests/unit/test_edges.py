# SPDX-License-Identifier: Apache-2.0
"""Edge sets of fillets and chamfers: the record and the tangent-chain rule."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from f2s.model.records import EdgeSet, edge_sets  # noqa: E402
from f2s.translate.edges import _grouped, _tangent_param  # noqa: E402


def chamfer_step(sets, reflected=None):
    step = {"edge_sets": sets}
    if reflected is not None:
        step["x"] = {"props": {"edgeSets": {"items": reflected}}}
    return step


class Records(unittest.TestCase):
    def test_sizes(self):
        s = chamfer_step(
            [
                {
                    "edge_points": [[0, 0, 5]],
                    "distance": {"expression": "3 mm"},
                    "distance2": {"expression": "2 mm"},
                    "kind": "TwoDistancesChamferEdgeSet",
                }
            ]
        )
        (es,) = edge_sets(s, ("distance", "radius"))
        self.assertEqual((es.size, es.size2, es.angle), ("3 mm", "2 mm", None))
        self.assertEqual(es.kind, "TwoDistancesChamferEdgeSet")

    def test_tangent_chain_from_the_reflection(self):
        s = chamfer_step(
            [{"edge_points": [[0, 0, 0]], "distance": {"expression": "1 mm"}}] * 2,
            reflected=[{"isTangentChain": True}, {"isTangentChain": False}],
        )
        self.assertEqual([es.tangent_chain for es in edge_sets(s, ("distance",))], [True, False])

    def test_reflection_of_another_length_is_not_paired(self):
        s = chamfer_step(
            [{"edge_points": [[0, 0, 0]], "distance": {"expression": "1 mm"}}],
            reflected=[{"isTangentChain": False}, {"isTangentChain": False}],
        )
        self.assertIsNone(edge_sets(s, ("distance",))[0].tangent_chain)

    def test_set_record_wins(self):
        s = chamfer_step(
            [{"edge_points": [[0, 0, 0]], "tangent_chain": True, "from_faces": 2}],
            reflected=[{"isTangentChain": False}],
        )
        es = edge_sets(s, ("distance",))[0]
        self.assertEqual((es.tangent_chain, es.from_faces), (True, 2))

    def test_flat_points_without_sets(self):
        (es,) = edge_sets({"edge_points": [[1, 2, 3]], "radius": {"expression": "2 mm"}}, ("radius",))
        self.assertEqual((es.points, es.size), ([[1, 2, 3]], "2 mm"))

    def test_empty_sets_are_dropped(self):
        self.assertEqual(edge_sets(chamfer_step([{"edge_points": []}]), ("distance",)), [])


class TangentChain(unittest.TestCase):
    def test_default_stays(self):
        self.assertIsNone(_tangent_param(EdgeSet(points=[])))
        self.assertIsNone(_tangent_param(EdgeSet(points=[], tangent_chain=True)))

    def test_off_where_fusion_had_it_off(self):
        self.assertFalse(_tangent_param(EdgeSet(points=[], tangent_chain=False)))

    def test_off_for_whole_faces(self):
        self.assertFalse(_tangent_param(EdgeSet(points=[], tangent_chain=True, from_faces=1)))


class Grouping(unittest.TestCase):
    @staticmethod
    def es(points, size="1 mm", from_faces=1):
        return EdgeSet(
            points=points, size=size, size2=None, angle=None, tangent_chain=False, from_faces=from_faces
        )

    def test_shared_edge_stays_with_the_first_set(self):
        a = self.es([[0, 0, 0], [1, 0, 0]])
        b = self.es([[1, 0, 0], [2, 0, 0]], size="1.00 mm")
        got = _grouped([a, b], lambda e: e.size)
        self.assertEqual([g[2] for g in got], [[[0, 0, 0], [1, 0, 0]], [[2, 0, 0]]])

    def test_same_settings_become_one_command(self):
        a = self.es([[0, 0, 0]])
        b = self.es([[5, 0, 0]])
        got = _grouped([a, b], lambda e: e.size)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][2], [[0, 0, 0], [5, 0, 0]])

    def test_set_with_nothing_left_is_dropped(self):
        a = self.es([[0, 0, 0]])
        b = self.es([[0, 0, 0]], size="2 mm")
        self.assertEqual(len(_grouped([a, b], lambda e: e.size)), 1)


if __name__ == "__main__":
    unittest.main()

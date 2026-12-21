# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.pipeline import _chamfer_per_edge, _chamfer_sides_swapped, _com_off


class ChamferSides(unittest.TestCase):
    def test_two_distances_swap(self):
        cmds = [{"command": "solid.chamfer", "params": {"distance": "2 mm", "distance2": "5 mm", "edges": []}}]
        got = _chamfer_sides_swapped(cmds)
        self.assertEqual(got[0]["params"]["distance"], "5 mm")
        self.assertEqual(got[0]["params"]["distance2"], "2 mm")

    def test_equal_or_single_distance_gives_none(self):
        self.assertIsNone(_chamfer_sides_swapped([{"command": "solid.chamfer", "params": {"distance": "2 mm"}}]))
        self.assertIsNone(_chamfer_sides_swapped([{"command": "solid.chamfer", "params": {"distance": "2 mm", "distance2": "2 mm"}}]))

    def test_centre_of_mass_tells_the_sides_apart(self):
        # WerkzeugKisteZubehör Fase1: same volume either way, the centre of mass moves
        fusion = [{"volume_mm3": 100.0, "center_of_mass": [0, 0, 0]}]
        right = [{"volume_mm3": 100.0, "center_of_mass": [0, 0, 0.0001]}]
        wrong = [{"volume_mm3": 100.0, "center_of_mass": [0.3, 0, -0.3]}]
        self.assertLess(_com_off(fusion, right), 1e-3)
        self.assertGreater(_com_off(fusion, wrong), 0.4)

    def test_split_per_edge(self):
        c = {"command": "solid.chamfer", "params": {"distance": "2 mm", "distance2": "5 mm", "edges": [[30, 20, 6.85], [30, 20, 9.55]]}}
        got = _chamfer_per_edge([c])
        self.assertEqual([g["params"]["edges"] for g in got], [[[30, 20, 6.85]], [[30, 20, 9.55]]])
        self.assertIsNone(_chamfer_per_edge([dict(c, params=dict(c["params"], edges=[[0, 0, 0]]))]))


if __name__ == "__main__":
    unittest.main()

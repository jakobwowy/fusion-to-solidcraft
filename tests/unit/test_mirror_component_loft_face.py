# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.errors import Skip
from f2s.translate.bodies import emit_mirror
from f2s.translate.loft import emit_loft

XZ = {"_": "construction_plane", "name": "XZ", "origin": [0.0, 0.0, 0.0], "normal": [0.0, 1.0, 0.0]}


def body(name, comp):
    return {"name": name, "component": comp, "solid": True}


def mirror_step(after):
    occ = {"_": "occurrence", "name": "case:1", "full_path": "case:1"}
    return {
        "entity": "MirrorFeature",
        "bodies_after": after,
        "x": {
            "props": {},
            "inputs": {"inputEntities": {"_": "list", "count": 1, "items": [occ]}, "mirrorPlane": XZ},
        },
    }


def ctx():
    return {
        "fusion_bodies": [body("Körper4", "Rotator"), body("Körper1", "case")],
        "names": {"Körper1": "Body2"},
    }


class MirrorComponent(unittest.TestCase):
    def test_mirrors_the_component_bodies_into_a_new_component(self):
        out, c = [], ctx()
        after = [body("Körper4", "Rotator"), body("Körper1", "case"), body("Körper3", "case(Mirror)")]
        emit_mirror(mirror_step(after), out, c)
        self.assertEqual(out[0]["command"], "solid.mirror")
        self.assertEqual(out[0]["params"]["bodies"], ["Body2"])
        self.assertNotIn("combine", out[0]["params"])
        self.assertEqual(
            out[1], {"command": "component.create", "params": {"name": "case(Mirror)", "activate": False}}
        )
        self.assertIn("case(Mirror)", c["components"])

    def test_body_count_that_does_not_fit_is_skipped(self):
        after = [body("Körper4", "Rotator"), body("Körper1", "case")]
        with self.assertRaises(Skip):
            emit_mirror(mirror_step(after), [], ctx())


def face(point, body_name, kind="Plane"):
    return {"_": "face", "face": {"surface": {"type": kind}, "point": point, "body": body_name}}


def loft_step(a, b):
    items = [
        {
            "_": "object",
            "type": "LoftSection",
            "endCondition": {"type": "LoftFreeEndCondition"},
            "entity": e,
            "index": i,
        }
        for i, e in enumerate((a, b))
    ]
    return {
        "entity": "LoftFeature",
        "operation": "0",
        "x": {"props": {"loftSections": {"_": "list", "count": 2, "items": items}, "isClosed": False}},
    }


class LoftFaceSection(unittest.TestCase):
    def test_planar_faces_are_sections(self):
        out = []
        c = {"names": {"Körper4": "Body1", "Körper6": "Body3"}, "sketches": set()}
        emit_loft(loft_step(face([29.2, 0, 0], "Körper4"), face([30.2, 0, 0], "Körper6")), out, c)
        self.assertEqual(
            out[0]["params"]["sections"],
            [{"face": [29.2, 0, 0], "body": "Body1"}, {"face": [30.2, 0, 0], "body": "Body3"}],
        )

    def test_shared_body_name_is_found_by_the_face_point(self):
        out = []
        c = {
            "names": {"Körper4 [Rotator]": "Body1", "Körper4 [Motor]": "Body7", "Körper6": "Body3"},
            "fusion_bodies": [
                {"name": "Körper4 [Rotator]", "bbox_mm": [[-25, -30, -38], [29.2, 30, 38]]},
                {"name": "Körper4 [Motor]", "bbox_mm": [[100, 0, 0], [120, 10, 10]]},
            ],
            "sketches": set(),
        }
        emit_loft(loft_step(face([29.2, 0, 0], "Körper4"), face([30.2, 0, 0], "Körper6")), out, c)
        self.assertEqual(out[0]["params"]["sections"][0]["body"], "Body1")

    def test_curved_face_is_not_a_section(self):
        c = {"names": {"Körper4": "Body1"}, "sketches": set()}
        with self.assertRaises(Skip):
            emit_loft(
                loft_step(face([29.2, 0, 0], "Körper4", "Cylinder"), face([30.2, 0, 0], "Körper4")), [], c
            )


if __name__ == "__main__":
    unittest.main()

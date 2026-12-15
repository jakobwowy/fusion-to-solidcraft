# SPDX-License-Identifier: Apache-2.0
import unittest

from f2s.report import classify, design_report, run_report

COV = {
    "design": "Griff",
    "steps_total": 4,
    "final_bodies_match": True,
    "steps": [
        {"index": 0, "name": "Skizze1", "entity": "Sketch", "status": "translated"},
        {
            "index": 1,
            "name": "Abrundung3",
            "entity": "FilletFeature",
            "status": "frozen",
            "frozen_because": "error: step 45 (solid.fillet): not supported yet: the fillet is larger than the faces "
            "beside its edges allow, at the edge ...; the geometry limits the radius to 0.580425 mm",
        },
        {
            "index": 2,
            "name": "Extrusion5",
            "entity": "ExtrudeFeature",
            "status": "skipped",
            "reason": "suppressed in Fusion",
        },
        {
            "index": 3,
            "name": "Spiegeln",
            "entity": "MirrorFeature",
            "status": "frozen",
            "frozen_because": "selection holds occurrence rather than bodies",
        },
    ],
}


class ConversionReport(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(classify("the blend failed (status 1001)")[0], "kernel-error")
        self.assertEqual(classify("no mapping for CutPasteBody yet")[0], "not-supported")
        cat, text = classify(
            "the chamfer is larger than the faces beside its edges allow; the largest distance that fits is 0.3876 mm"
        )
        self.assertEqual(cat, "kernel-limit")
        self.assertIn("0.3876 mm", text)

    def test_design_report(self):
        md = design_report(COV)
        self.assertIn("1 of 4 timeline steps became SolidCraft features, 2 not converted.", md)
        self.assertIn("| 1 | Abrundung3 | FilletFeature | Fusion's geometry taken over", md)
        self.assertIn("0.580425 mm", md)
        self.assertIn("step 2 Extrusion5 (ExtrudeFeature): suppressed in Fusion", md)

    def test_run_report(self):
        md = run_report([COV])
        self.assertIn("## Beyond what SolidCraft's kernel can build (1)", md)
        self.assertIn("## Not supported by the converter yet (1)", md)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Golden tests for the Fusion->SolidCraft timeline translator.

Each case hand-authors a timeline exactly as ExtractTimeline.py emits it, for a part whose volume
can be computed by hand. The translator builds it and we compare against that analytic value, so a
regression shows up as a number rather than as a part that merely looks plausible.

Includes negative controls: a feature type with no mapping, and a suppressed feature. A translator
that silently "handles" those would be worse than one that admits the gap, so the suite fails if
they come back translated.

    python run_golden.py
"""

import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TRANSLATOR = os.path.join(ROOT, "timeline_to_solidcraft.py")
sys.path.insert(0, ROOT)
from timeline_to_solidcraft import find_cli  # noqa: E402

CLI = find_cli()

# Measured from a control (cylinder r10 h20 reads 1.13e-4 low): curved faces are measured from a
# tessellation, so anything at or below this is the measurement floor, not a translation error.
TOL = 2e-3


def sketch_rect(w, h, name="Sketch1", x0=0.0, y0=0.0):
    c = [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]
    return {
        "name": name,
        "plane": {"name": "XY", "kind": "ConstructionPlane"},
        "curves": [
            {"type": "line", "construction": False, "start": c[i], "end": c[(i + 1) % 4]} for i in range(4)
        ],
        "constraints": [],
        "dimensions": [],
        "profile_count": 1,
    }


def design(name, params, timeline):
    return {
        "name": name,
        "id": name,
        "version": 1,
        "path": "Golden/" + name,
        "units": "mm",
        "parameters": params,
        "timeline": timeline,
        "components": [],
        "stats": {},
    }


def case_rounded_plate():
    W, H, T, R = 60.0, 40.0, 12.0, 5.0
    doc = design(
        "RoundedPlate",
        [
            {"name": "plate_t", "expression": "12 mm", "unit": "mm", "value": 1.2, "comment": ""},
            {"name": "corner_r", "expression": "5 mm", "unit": "mm", "value": 0.5, "comment": ""},
        ],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(W, H),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "plate_t", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
            },
            {
                "index": 2,
                "name": "Fillet1",
                "entity": "FilletFeature",
                "suppressed": False,
                "radius": {"expression": "corner_r", "value_mm": R},
                "edge_count": 4,
                "edge_points": [[0, 0, T / 2], [W, 0, T / 2], [W, H, T / 2], [0, H, T / 2]],
            },
        ],
    )
    vol = W * H * T - 4 * (R * R - math.pi * R * R / 4) * T
    return doc, vol, 3


def case_chamfered_block():
    W, H, T, D = 50.0, 30.0, 20.0, 3.0
    doc = design(
        "ChamferedBlock",
        [{"name": "ch", "expression": "3 mm", "unit": "mm", "value": 0.3, "comment": ""}],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(W, H),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "20 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
            },
            {
                "index": 2,
                "name": "Chamfer1",
                "entity": "ChamferFeature",
                "suppressed": False,
                "distance": {"expression": "ch", "value_mm": D},
                "edge_count": 4,
                "edge_points": [[0, 0, T / 2], [W, 0, T / 2], [W, H, T / 2], [0, H, T / 2]],
            },
        ],
    )
    vol = W * H * T - 4 * (D * D / 2) * T
    return doc, vol, 3


def case_shelled_box():
    S, T, TH = 40.0, 30.0, 2.0
    doc = design(
        "ShelledBox",
        [{"name": "wall", "expression": "2 mm", "unit": "mm", "value": 0.2, "comment": ""}],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(S, S),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "30 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
            {
                "index": 2,
                "name": "Shell1",
                "entity": "ShellFeature",
                "suppressed": False,
                "thickness": {"expression": "wall", "value_mm": TH},
                "face_count": 1,
                "face_points": [[S / 2, S / 2, T]],
            },
        ],
    )
    inner = (S - 2 * TH) ** 2 * (T - TH)
    return doc, S * S * T - inner, 3


def case_parametric_rebuild():
    """The point of the whole exercise: the rebuilt part must still be driven by parameters."""
    W, H = 50.0, 25.0
    doc = design(
        "ParametricPlate",
        [{"name": "thk", "expression": "8 mm", "unit": "mm", "value": 0.8, "comment": ""}],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(W, H),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "thk", "value_mm": 8.0},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
            },
        ],
    )
    return doc, W * H * 8.0, 2


def case_negative_controls():
    """A feature with no mapping must be reported, not absorbed; a suppressed one is translated
    and suppressed (16 Dec), so it must not change the volume."""
    W, H = 30.0, 20.0
    doc = design(
        "NegativeControls",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(W, H),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "10 mm", "value_mm": 10.0},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
            },
            {"index": 2, "name": "Loft1", "entity": "LoftFeature", "suppressed": False},
            {
                "index": 3,
                "name": "Fillet_off",
                "entity": "FilletFeature",
                "suppressed": True,
                "radius": {"expression": "2 mm", "value_mm": 2.0},
                "edge_points": [[0, 0, 5]],
                "edge_count": 1,
            },
        ],
    )
    return doc, W * H * 10.0, 3  # sketch, extrude and the suppressed fillet; not the loft


def case_constrained_sketch():
    """Re-applying Fusion's constraints must not change the solid, or over-constrain it."""
    W, H, T = 45.0, 25.0, 10.0
    sk = sketch_rect(W, H)
    # Tokens are what tie a constraint back to its curves; Fusion supplies them per entity.
    for i, c in enumerate(sk["curves"]):
        c["token"] = f"tok{i}"
    sk["constraints"] = [
        {"type": "parallel", "refs": ["tok0", "tok2"]},
        {"type": "parallel", "refs": ["tok1", "tok3"]},
        {"type": "equal", "refs": ["tok0", "tok2"]},
    ]
    sk["dimensions"] = [
        {"type": "linear", "expression": "plate_w", "value_mm": W, "refs": ["tok0"]},
    ]
    doc = design(
        "ConstrainedSketch",
        [{"name": "plate_w", "expression": "45 mm", "unit": "mm", "value": 4.5, "comment": ""}],
        [
            {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "10 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
            },
        ],
    )
    return doc, W * H * T, 2


def case_start_at_face():
    """An extrude that starts at a face ("From object"), not on its sketch plane.

    Built on the sketch plane instead, the boss sits inside the block and the join adds nothing.
    """
    S, T, B, H = 40.0, 10.0, 10.0, 5.0
    boss = sketch_rect(B, B, name="Sketch2", x0=(S - B) / 2, y0=(S - B) / 2)
    doc = design(
        "StartAtFace",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(S, S),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "10 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
            {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": boss},
            {
                "index": 3,
                "name": "Extrude2",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": H},
                "operation": "0",
                "start_definition": "FromEntityStartDefinition",
                "start_offset": {"expression": "0.00 mm", "value_mm": 0.0},
                "profiles": [{"sketch": "Sketch2", "point": [S / 2, S / 2], "area_mm2": B * B}],
                "x": {
                    "props": {
                        "startExtent": {
                            "_": "object",
                            "type": "FromEntityStartDefinition",
                            "entity": {
                                "_": "face",
                                "face": {
                                    "surface": {
                                        "type": "Plane",
                                        "origin": [S / 2, S / 2, T],
                                        "normal": [0.0, 0.0, 1.0],
                                    }
                                },
                            },
                        }
                    }
                },
            },
        ],
    )
    return doc, S * S * T + B * B * H, 4, {"min": [0, 0, 0], "max": [S, S, T + H]}


def case_zup_xz_sketch():
    """A sketch on XZ in a Z-up design: Fusion's sketch axes there are x = -Z, y = -X.

    The curves are in those sketch coordinates; drawn on SolidCraft's own "XZ" (x = X, y = -Z)
    the part comes out turned 90 degrees about Y with the same volume, so the box is checked.
    """
    W, H, T = 10.0, 2.0, 5.0
    sk = sketch_rect(W, H, x0=10.0, y0=1.0)
    sk["plane"] = {"name": "XZ", "kind": "ConstructionPlane"}
    sk["transform"] = [-0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    doc = design(
        "ZUpXZSketch",
        [],
        [
            {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [15.0, 2.0], "area_mm2": W * H}],
            },
        ],
    )
    return doc, W * H * T, 2, {"min": [-3, 0, -20], "max": [-1, T, -10]}


def _hole_step(index, positions, diameter, extent, faces=None):
    """A HoleFeature record as the extractor writes it: sketch points in world millimetres."""
    items = [{"_": "sketch_point", "at": q[:2], "world": q, "sketch": "Sketch1"} for q in positions]
    x = {
        "props": {
            "type": "HoleFeature",
            "direction": {"_": "vector", "v": [0.0, 0.0, -1.0]},
            "extentDefinition": extent,
            "holeDiameter": {
                "_": "parameter",
                "expression": f"{diameter} mm",
                "value": diameter / 10.0,
                "unit": "mm",
            },
            "holePositionDefinition": {
                "_": "object",
                "type": "SketchPointsHolePositionDefinition",
                "sketchPoints": {
                    "_": "list",
                    "type": "ObjectCollection",
                    "count": len(items),
                    "items": items,
                },
            },
            "holeTapType": 0,
            "holeType": 0,
            "position": {"_": "point", "mm": positions[0]},
            "tipAngle": {"_": "parameter", "expression": "180.00 deg", "value": math.pi, "unit": "deg"},
        }
    }
    if faces is not None:
        x["faces"], x["face_count"] = faces, len(faces)
    return {
        "index": index,
        "name": "Hole1",
        "entity": "HoleFeature",
        "suppressed": False,
        "extent_definition": extent["type"],
        "x": x,
    }


def case_holes_at_sketch_points():
    """One hole feature on two sketch points: both must be drilled, not only the first."""
    W, H, T, D = 60.0, 20.0, 10.0, 4.0
    doc = design(
        "HolesAtSketchPoints",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(W, H),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "10 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
            },
            _hole_step(
                2,
                [[15.0, 10.0, T], [45.0, 10.0, T]],
                D,
                {"_": "object", "type": "ThroughAllExtentDefinition"},
            ),
        ],
    )
    return doc, W * H * T - 2 * math.pi * (D / 2) ** 2 * T, 3


def case_holes_points_from_faces():
    """Two sketch points, but the extract lists none (DachFensterStuff): the second hole comes from the
    hole's recorded cylinder faces, not left out."""
    doc, vol, n = case_holes_at_sketch_points()
    doc.update(name="HolesPointsFromFaces", id="HolesPointsFromFaces", path="Golden/HolesPointsFromFaces")
    T, D = 10.0, 4.0
    hole = doc["timeline"][2]
    hole["x"]["props"]["holePositionDefinition"] = {"_": "object", "type": "SketchPointsHolePositionDefinition"}
    hole["x"]["faces"] = [
        {"surface": {"type": "Cylinder", "origin": [cx, 10.0, T / 2], "axis": [0.0, 0.0, -1.0], "radius_mm": D / 2},
         "body": "Body1", "bbox_mm": [[cx - D / 2, 10.0 - D / 2, 0.0], [cx + D / 2, 10.0 + D / 2, T]]}
        for cx in (15.0, 45.0)
    ]
    hole["x"]["face_count"] = 2
    return doc, vol, n


def case_counterbore_before_material():
    """Counterbore measured from a sketch point 2 mm above the plate, 2 mm deep (KabelClip Bohrung1):
    in Fusion it ends at the top face and leaves only the plain hole. SolidCraft refuses such a
    counterbore; the step must still build, not drop the hole."""
    W, H, T, D = 30.0, 20.0, 10.0, 4.0
    hole = _hole_step(2, [[15.0, 10.0, T + 2.0]], D, {"_": "object", "type": "ThroughAllExtentDefinition"})
    pr = hole["x"]["props"]
    pr["holePositionDefinition"] = {"_": "object", "type": "SketchPointHolePositionDefinition",
                                    "sketchPoint": {"_": "sketch_point", "at": [15.0, 10.0], "world": [15.0, 10.0, T + 2.0], "sketch": "Sketch1"}}
    pr["holeType"] = 1
    pr["counterboreDiameter"] = {"_": "parameter", "expression": "8 mm", "value": 0.8, "unit": "mm"}
    pr["counterboreDepth"] = {"_": "parameter", "expression": "2 mm", "value": 0.2, "unit": "mm"}
    doc = design(
        "CounterboreBeforeMaterial",
        [],
        [
            {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sketch_rect(W, H)},
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "10 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
            },
            hole,
        ],
    )
    return doc, W * H * T - math.pi * (D / 2) ** 2 * T, 3


def case_hole_to_face():
    """A hole drilled "to" a face, with material beyond it: drilled through, it comes out wrong.

    A 40 x 40 x 20 block with its right half cut down to a step at z = 12; the hole on the left
    half stops at the step's height. Its cylinder face is what the extractor records.
    """
    S, T, Z, D = 40.0, 20.0, 12.0, 6.0
    step_sk = sketch_rect(S / 2, S, name="Sketch2", x0=S / 2)
    step_sk["plane"] = {"name": "Plane1", "kind": "ConstructionPlane"}
    step_sk["transform"] = [
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        0.0,
        1.0,
        T / 10.0,
        0.0,
        0.0,
        0.0,
        1.0,
    ]
    hole_face = {
        "surface": {
            "type": "Cylinder",
            "origin": [10.0, 20.0, 16.0],
            "axis": [0.0, 0.0, -1.0],
            "radius_mm": D / 2,
        },
        "point": [10.0 - D / 2, 20.0, 16.0],
        "bbox_mm": [[10.0 - D / 2, 20.0 - D / 2, Z], [10.0 + D / 2, 20.0 + D / 2, T]],
    }
    doc = design(
        "HoleToFace",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(S, S),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "20 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
            {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": step_sk},
            {
                "index": 3,
                "name": "Extrude2",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "-8 mm", "value_mm": Z - T},
                "operation": "1",
                "profiles": [{"sketch": "Sketch2", "point": [S * 0.75, S / 2], "area_mm2": S * S / 2}],
            },
            _hole_step(
                4,
                [[10.0, 20.0, T]],
                D,
                {"_": "object", "type": "OneSideToExtentDefinition", "matchShape": False},
                faces=[hole_face],
            ),
        ],
    )
    vol = S * S * T - (S / 2) * S * (T - Z) - math.pi * (D / 2) ** 2 * (T - Z)
    return doc, vol, 5


def case_marker_after_suppressed():
    """A design saved with its timeline marker rolled back, and a suppressed step before it.

    The rebuild rolls its own marker to the same step. A skipped step must still count, or the
    marker lands one step too late and the boss after it is built as well.
    (Marker 4: Sketch1 to Sketch2 stay, Extrude2 onwards is rolled back.)
    """
    S, T, B, H = 40.0, 10.0, 10.0, 5.0
    top = {"name": "Plane1", "kind": "ConstructionPlane"}
    frame = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, T / 10.0, 0.0, 0.0, 0.0, 1.0]
    sk2 = sketch_rect(B, B, name="Sketch2", x0=5.0, y0=5.0)
    sk3 = sketch_rect(B, B, name="Sketch3", x0=25.0, y0=25.0)
    for sk in (sk2, sk3):
        sk["plane"], sk["transform"] = dict(top), list(frame)
    doc = design(
        "MarkerAfterSuppressed",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(S, S),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "10 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
            {
                "index": 2,
                "name": "Fillet_off",
                "entity": "FilletFeature",
                "suppressed": True,
                "radius": {"expression": "2 mm", "value_mm": 2.0},
                "edge_points": [[0, 0, 5]],
                "edge_count": 1,
            },
            {"index": 3, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": sk2},
            {
                "index": 4,
                "name": "Extrude2",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": H},
                "operation": "0",
                "profiles": [{"sketch": "Sketch2", "point": [10.0, 10.0], "area_mm2": B * B}],
            },
            {"index": 5, "name": "Sketch3", "entity": "Sketch", "suppressed": False, "sketch": sk3},
            {
                "index": 6,
                "name": "Extrude3",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": H},
                "operation": "0",
                "profiles": [{"sketch": "Sketch3", "point": [30.0, 30.0], "area_mm2": B * B}],
            },
        ],
    )
    doc["marker_position"] = 4  # saved with Extrude2 and everything after it rolled back
    return doc, S * S * T, 7  # the suppressed fillet is translated too (16 Dec), suppressed


def case_two_distance_chamfer():
    """A chamfer with two distances: each vertical edge loses a right triangle D1 x D2.

    Taken as an equal-distance chamfer of D1, the second distance is lost and the triangles
    come out D1 x D1.
    """
    W, H, T, D1, D2 = 50.0, 30.0, 20.0, 3.0, 2.0
    doc = design(
        "TwoDistanceChamfer",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(W, H),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "20 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [W / 2, H / 2], "area_mm2": W * H}],
            },
            {
                "index": 2,
                "name": "Chamfer1",
                "entity": "ChamferFeature",
                "suppressed": False,
                "edge_count": 4,
                "edge_sets": [
                    {
                        "edge_points": [[0, 0, T / 2], [W, 0, T / 2], [W, H, T / 2], [0, H, T / 2]],
                        "kind": "TwoDistancesChamferEdgeSet",
                        "distance": {"expression": "3 mm", "value_mm": D1},
                        "distance2": {"expression": "2 mm", "value_mm": D2},
                    }
                ],
            },
        ],
    )
    return doc, W * H * T - 4 * (D1 * D2 / 2) * T, 3


def case_offset_start():
    """An extrude that starts an offset away from its sketch plane ("Offset" start).

    Fusion counts the offset along the sketch normal; the offset is a parameter, so it has to
    stay an expression. Built from the plane instead, the block sits 3 mm too low.
    """
    S, D, O = 10.0, 5.0, 3.0
    sk = sketch_rect(S, S)
    sk["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    doc = design(
        "OffsetStart",
        [{"name": "lift", "expression": "3 mm", "unit": "mm", "value": 0.3, "comment": ""}],
        [
            {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk},
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": D},
                "operation": "3",
                "start_definition": "OffsetStartDefinition",
                "start_offset": {"expression": "lift", "value_mm": O},
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
        ],
    )
    return doc, S * S * D, 2, {"min": [0, 0, O], "max": [S, S, O + D]}


def case_unitless_parameter():
    """A count parameter ("3 blocks") must stay without a unit.

    Created as a length, `count * 10 mm` is an area: the engine refuses the parameter, and
    every feature that names it fails with "unknown parameter".
    """
    S = 10.0
    doc = design(
        "UnitlessParameter",
        [
            {"name": "blocks", "expression": "3", "unit": "", "value": 3.0, "comment": ""},
            {"name": "height", "expression": "blocks * 10 mm", "unit": "mm", "value": 3.0, "comment": ""},
        ],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(S, S),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "height", "value_mm": 30.0},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
        ],
    )
    return doc, S * S * 30.0, 2


def case_half_revolve():
    """A revolve of 180 degrees, its angle only in Fusion's extent record.

    Taken as the default 360 degrees, the part has twice the volume.
    """
    L, R0, R1 = 10.0, 5.0, 15.0
    doc = design(
        "HalfRevolve",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(L, R1 - R0, y0=R0),
            },
            {
                "index": 1,
                "name": "Revolve1",
                "entity": "RevolveFeature",
                "suppressed": False,
                "operation": "3",
                "axis": {"start": [0.0, 0.0, 0.0], "end": [10.0, 0.0, 0.0], "kind": "ConstructionAxis"},
                "profiles": [
                    {"sketch": "Sketch1", "point": [L / 2, (R0 + R1) / 2], "area_mm2": L * (R1 - R0)}
                ],
                "x": {
                    "props": {
                        "extentDefinition": {
                            "_": "object",
                            "type": "AngleExtentDefinition",
                            "angle": {"_": "parameter", "expression": "180.0 deg", "value": math.pi},
                            "isSymmetric": False,
                        }
                    }
                },
            },
        ],
    )
    return doc, math.pi * (R1 * R1 - R0 * R0) * L / 2, 2


def case_empty_base_feature():
    """An empty base feature at the start of the timeline holds no body and is passed over.

    Its STEP file has no solid; importing it failed the whole design at its first step.
    """
    S = 10.0
    doc = design(
        "EmptyBaseFeature",
        [],
        [
            {
                "index": 0,
                "name": "Basiselement1",
                "entity": "BaseFeature",
                "suppressed": False,
                "state_step": {"scope": "all", "bodies": [], "bodies_shown": 0, "file": "missing.base0.step"},
                "bodies_after": [],
            },
            {
                "index": 1,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(S, S),
            },
            {
                "index": 2,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": 5.0},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
        ],
    )
    return doc, S * S * 5.0, 3


def case_occurrence_deleted():
    """A placement whose entry comes again with all its bodies gone was deleted in Fusion
    (StromanschlussFürAbsaugung, ConnectionZ-AxisRouter:1 at step 10): its body must go too.

    Component A builds a 10 x 10 x 5 block, then its placement is deleted; component B builds
    a 20 x 10 x 5 block beside it. Only B's block is left.
    """
    S = 10.0

    def body(name, comp, x0, w):
        return {"name": name, "component": comp, "solid": True, "visible": True,
                "bbox_mm": [[x0, 0.0, 0.0], [x0 + w, S, 5.0]], "volume_mm3": w * S * 5.0,
                "center_of_mass": [x0 + w / 2, S / 2, 2.5]}

    a, b = body("Körper1", "A", 0.0, S), body("Körper1", "B", 30.0, 2 * S)

    def occ(i, comp, after):
        return {"index": i, "name": comp + ":1", "entity": "Occurrence", "component": comp,
                "referenced": False, "visible": True, "suppressed": False, "bodies_after": after}

    def extrude(i, sk, w, x0, after):
        return {"index": i, "name": "Extrude" + str(i), "entity": "ExtrudeFeature", "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": 5.0}, "operation": "3",
                "profiles": [{"sketch": sk, "point": [x0 + w / 2, S / 2], "area_mm2": w * S}],
                "bodies_after": after}

    doc = design(
        "OccurrenceDeleted",
        [],
        [
            occ(0, "A", []),
            {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sketch_rect(S, S), "bodies_after": []},
            extrude(2, "Sketch1", S, 0.0, [a]),
            occ(3, "A", []),
            occ(4, "B", []),
            {"index": 5, "name": "Sketch2", "entity": "Sketch", "suppressed": False,
             "sketch": sketch_rect(2 * S, S, name="Sketch2", x0=30.0), "bodies_after": []},
            extrude(6, "Sketch2", 2 * S, 30.0, [b]),
        ],
    )
    return doc, 2 * S * S * 5.0, 7


def case_empty_sketch():
    """A sketch that holds only its origin point is empty in Fusion too and is rebuilt as an
    empty sketch (VisionPlates Skizze1), not left out as unreadable.
    """
    S = 10.0
    empty = {
        "name": "Sketch0",
        "plane": {"name": "XY", "kind": "ConstructionPlane"},
        "curves": [],
        "points": [{"x": 0.0, "y": 0.0}],
        "constraints": [],
        "dimensions": [],
        "profile_count": 0,
    }
    doc = design(
        "EmptySketch",
        [],
        [
            {"index": 0, "name": "Sketch0", "entity": "Sketch", "suppressed": False, "sketch": empty},
            {"index": 1, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sketch_rect(S, S)},
            {
                "index": 2,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": 5.0},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
        ],
    )
    return doc, S * S * 5.0, 3


def case_through_all_cut():
    """A through-all cut against the sketch normal: the hole goes through the whole block."""
    S, T, H = 40.0, 10.0, 10.0
    hole = sketch_rect(H, H, name="Sketch2", x0=(S - H) / 2, y0=(S - H) / 2)
    hole["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    hole["plane"] = {"name": "Top", "kind": "ConstructionPlane"}
    doc = design(
        "ThroughAllCut",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(S, S),
            },
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "10 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [S / 2, S / 2], "area_mm2": S * S}],
            },
            {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": hole},
            {
                "index": 3,
                "name": "Extrude2",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "operation": "1",
                "extent_definition": "ThroughAllExtentDefinition",
                "profiles": [{"sketch": "Sketch2", "point": [S / 2, S / 2], "area_mm2": H * H}],
                "x": {
                    "props": {
                        "extentOne": {"type": "ThroughAllExtentDefinition", "isPositiveDirection": False}
                    }
                },
            },
        ],
    )
    return doc, (S * S - H * H) * T, 4


def case_loft_frustum():
    """A loft between two sketch profiles: a square of 20 mm and one of 10 mm, 10 mm above it."""
    A, B, H = 20.0, 10.0, 10.0
    top = sketch_rect(B, B, name="Sketch2", x0=(A - B) / 2, y0=(A - B) / 2)
    top["plane"] = {"name": "Ebene1", "kind": "ConstructionPlane"}
    top["transform"] = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, H / 10.0, 0.0, 0.0, 0.0, 1.0]

    def sec(i, sketch, area, c):
        return {
            "_": "object",
            "type": "LoftSection",
            "index": i,
            "endCondition": {"_": "object", "type": "LoftFreeEndCondition"},
            "entity": {"_": "profile", "sketch": sketch, "area_mm2": area, "centroid_raw": c},
        }

    doc = design(
        "LoftFrustum",
        [],
        [
            {
                "index": 0,
                "name": "Sketch1",
                "entity": "Sketch",
                "suppressed": False,
                "sketch": sketch_rect(A, A),
            },
            {"index": 1, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": top},
            {
                "index": 2,
                "name": "Loft1",
                "entity": "LoftFeature",
                "suppressed": False,
                "operation": "3",
                "x": {
                    "props": {
                        "loftSections": {
                            "_": "list",
                            "count": 2,
                            "items": [
                                sec(0, "Sketch1", A * A, [A / 2, A / 2, 0.0]),
                                sec(1, "Sketch2", B * B, [A / 2, A / 2, 0.0]),
                            ],
                        },
                        "centerLineOrRails": {"_": "list", "count": 0, "items": []},
                        "isClosed": False,
                    }
                },
            },
        ],
    )
    return doc, H / 3 * (A * A + B * B + A * B), 3


def case_sweep_along_line():
    """A circle swept along a sketch line named by its Fusion token: a cylinder."""
    R, L = 2.0, 50.0
    prof = {
        "name": "Sketch1",
        "plane": {"name": "XZ", "kind": "ConstructionPlane"},
        "curves": [{"type": "circle", "construction": False, "center": [0.0, 0.0], "radius_mm": R}],
        "constraints": [],
        "dimensions": [],
        "profile_count": 1,
    }
    path = {
        "name": "Sketch2",
        "plane": {"name": "XY", "kind": "ConstructionPlane"},
        "curves": [
            {"type": "line", "construction": False, "start": [0.0, 0.0], "end": [0.0, L], "token": "pathline"}
        ],
        "constraints": [],
        "dimensions": [],
        "profile_count": 0,
    }
    doc = design(
        "SweepAlongLine",
        [],
        [
            {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": prof},
            {"index": 1, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": path},
            {
                "index": 2,
                "name": "Sweep1",
                "entity": "SweepFeature",
                "suppressed": False,
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [0.0, 0.0], "area_mm2": math.pi * R * R}],
                "x": {
                    "props": {"orientation": 1, "profileScaling": 0, "taperAngle": {"expression": "0.0 deg"}},
                    "inputs": {
                        "path": {
                            "_": "list",
                            "count": 1,
                            "items": [
                                {"entity": {"_": "sketch_entity", "sketch": "Sketch2", "token": "pathline"}}
                            ],
                        }
                    },
                },
            },
        ],
    )
    return doc, math.pi * R * R * L, 3


def case_face_sketch_turned():
    """A sketch on a side face whose own axes SolidCraft turns when it attaches it (20 Dec).

    The start face of an extrusion from YZ, at x 0, looks along -x; Fusion's sketch has x_dir (0, -1, 0), y_dir (0, 0, 1). A new
    attachment there comes with an anchor of its own (x_axis [-1, 0]), and taking the reported plane
    for the face's base frame turned the sketch by 180 deg: the off-centre boss then left the face
    (Makita adapter, Skizze4). The bounding box tells the two apart, the volume does not.
    """
    L, H, T, D = 40.0, 10.0, 10.0, 5.0
    sk1 = sketch_rect(L, H)  # on YZ: world y 0..40, z 0..10, extruded along +x
    sk1["plane"] = {"name": "YZ", "kind": "ConstructionPlane"}
    sk1["transform"] = [0.0, 0.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    sk2 = sketch_rect(8.0, 4.0, name="Sketch2", x0=-12.0, y0=2.0)  # on the start face: y 4..12, z 2..6
    sk2["plane"] = {"name": "Plane1", "kind": "ConstructionPlane"}
    sk2["transform"] = [0.0, 0.0, -1.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    doc = design(
        "FaceSketchTurned",
        [],
        [
            {"index": 0, "name": "Sketch1", "entity": "Sketch", "suppressed": False, "sketch": sk1},
            {
                "index": 1,
                "name": "Extrude1",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "10 mm", "value_mm": T},
                "operation": "3",
                "profiles": [{"sketch": "Sketch1", "point": [L / 2, H / 2], "area_mm2": L * H}],
            },
            {"index": 2, "name": "Sketch2", "entity": "Sketch", "suppressed": False, "sketch": sk2},
            {
                "index": 3,
                "name": "Extrude2",
                "entity": "ExtrudeFeature",
                "suppressed": False,
                "distance": {"expression": "5 mm", "value_mm": D},
                "operation": "0",
                "profiles": [{"sketch": "Sketch2", "point": [-8.0, 4.0], "area_mm2": 32.0}],
            },
        ],
    )
    box = {"min": [-D, 0.0, 0.0], "max": [T, L, H]}
    return doc, L * H * T + 32.0 * D, 4, box


CASES = [
    case_rounded_plate,
    case_chamfered_block,
    case_shelled_box,
    case_parametric_rebuild,
    case_negative_controls,
    case_constrained_sketch,
    case_start_at_face,
    case_zup_xz_sketch,
    case_holes_at_sketch_points,
    case_holes_points_from_faces,
    case_counterbore_before_material,
    case_hole_to_face,
    case_marker_after_suppressed,
    case_two_distance_chamfer,
    case_offset_start,
    case_unitless_parameter,
    case_half_revolve,
    case_empty_base_feature,
    case_occurrence_deleted,
    case_empty_sketch,
    case_through_all_cut,
    case_loft_frustum,
    case_sweep_along_line,
    case_face_sketch_turned,
]


def run(cmd):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300
    )


def measure(path):
    p = run([CLI, "eval", os.path.abspath(path)])
    txt = (p.stdout or "").strip()
    if not txt.startswith("{"):
        return None, (p.stderr or p.stdout or "no output").strip()[:200]
    d = json.loads(txt)
    return d, None


def main():
    if not os.path.exists(CLI):
        sys.exit("solidcraft-cli not found at " + CLI)

    print("{:<20} {:>14} {:>14} {:>10}  {}".format("case", "expected", "built", "drift", "result"))
    print("-" * 78)

    failures = []
    for fn in CASES:
        doc, expected_vol, expected_steps, *rest = fn()
        expected_box = rest[0] if rest else None
        name = doc["name"]
        tj = os.path.join(HERE, name + ".timeline.json")
        sj = os.path.join(HERE, name + ".json")
        with open(tj, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)

        argv = [sys.executable, TRANSLATOR, tj, "-o", sj]
        if name == "ConstrainedSketch":
            argv.append("--constraints")
        p = run(argv)
        if p.returncode != 0:
            failures.append((name, "translator failed: " + (p.stderr or "")[:160]))
            print("{:<20} {:>14} {:>14} {:>10}  TRANSLATOR FAILED".format(name, "-", "-", "-"))
            continue

        with open(os.path.splitext(sj)[0] + ".coverage.json", encoding="utf-8") as fh:
            cov = json.load(fh)

        if name == "FaceSketchTurned":
            # the sketch must end up attached to the face: a turned anchor changes the bodies, the
            # attachment is then dropped and the sketch stays a fixed plane (no longer follows the face)
            with open(sj, encoding="utf-8") as fh:
                script = json.load(fh)["commands"]
            if not any(
                c["command"] == "sketch.create" and isinstance(c["params"].get("plane"), dict) and "face" in c["params"]["plane"]
                for c in script
            ):
                failures.append((name, "Sketch2 not attached to the face"))

        if cov["steps_translated"] != expected_steps:
            failures.append(
                (name, "translated {} steps, expected {}".format(cov["steps_translated"], expected_steps))
            )

        d, err = measure(sj)
        if err:
            failures.append((name, "build failed: " + err))
            print("{:<20} {:>14.4f} {:>14} {:>10}  BUILD FAILED".format(name, expected_vol, "-", "-"))
            continue

        got = d["total"]["volume_mm3"]
        drift = abs(got - expected_vol) / expected_vol
        ok = drift <= TOL
        if not ok:
            failures.append((name, f"volume drift {drift:.3e} over tolerance"))
        if expected_box:
            # Same volume in the wrong place or orientation is still wrong.
            boxes = [b["bbox"] for b in d.get("bodies") or [] if b.get("bbox")]
            box = (
                {
                    "min": [min(b["min"][k] for b in boxes) for k in range(3)],
                    "max": [max(b["max"][k] for b in boxes) for k in range(3)],
                }
                if boxes
                else None
            )
            if not box or any(
                abs(box[e][k] - expected_box[e][k]) > 1e-3 for e in ("min", "max") for k in range(3)
            ):
                ok = False
                failures.append((name, f"bounding box {box} not {expected_box}"))
        print(
            "{:<20} {:>14.4f} {:>14.4f} {:>10.2e}  {}".format(
                name, expected_vol, got, drift, "pass" if ok else "FAIL"
            )
        )

    # The parametric case must actually rebuild when the parameter changes.
    print("\nparametric rebuild check")
    sj = os.path.join(HERE, "ParametricPlate.json")
    bump = os.path.join(HERE, "_bump.json")
    with open(bump, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "commands": [
                    {"command": "parameters.change", "params": {"name": "thk", "expression": "20 mm"}}
                ]
            },
            fh,
        )
    out = os.path.join(HERE, "_bumped.json")
    run([CLI, "run", os.path.abspath(sj), "--quiet", "--save", os.path.abspath(out)])
    run(
        [
            CLI,
            "run",
            os.path.abspath(bump),
            "--in",
            os.path.abspath(out),
            "--quiet",
            "--save",
            os.path.abspath(out),
        ]
    )
    d, err = measure(out)
    want = 50.0 * 25.0 * 20.0
    if err or not d:
        failures.append(("ParametricPlate", "rebuild failed: " + str(err)))
        print(f"  FAILED: {err}")
    else:
        got = d["total"]["volume_mm3"]
        ok = abs(got - want) / want <= TOL
        print(
            "  thk 8mm -> 20mm: expected {:.1f}, got {:.4f}  {}".format(want, got, "pass" if ok else "FAIL")
        )
        if not ok:
            failures.append(("ParametricPlate", f"rebuild gave {got} not {want}"))

    print("\n" + "=" * 78)
    if failures:
        print(f"{len(failures)} FAILURE(S)")
        for n, why in failures:
            print(f"  {n}: {why}")
        return 1
    print("all golden cases pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())

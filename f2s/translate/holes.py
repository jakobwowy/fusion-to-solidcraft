# SPDX-License-Identifier: Apache-2.0
"""Holes."""

import math

from f2s.errors import Skip
from f2s.geometry.vec import _dot
from f2s.model.values import _mm, _unwrap, _x

def _hole_positions(p):
    """Every point the hole is drilled at, in world millimetres.

    One Fusion hole feature can sit on several sketch points; `position` is only the first of
    them, so drilling at it alone left the others out.
    """
    pd = p.get("holePositionDefinition") or {}
    items = ((pd.get("sketchPoints") or {}).get("items") or []) if isinstance(pd, dict) else []
    if items and (pd.get("sketchPoints") or {}).get("count", len(items)) > len(items):
        raise Skip("hole sits on more sketch points than were recorded")
    pts = [i.get("world") for i in items if isinstance(i, dict)]
    if items and all(isinstance(q, list) and len(q) == 3 for q in pts):
        return pts
    pos = _unwrap(p.get("position"))
    return [pos] if pos else []


def _hole_ends(x, positions, diameter, direction):
    """[(entry point, end point)] per hole of a hole drilled "to" a face.

    The extractor does not record the face the hole stops at (endFaces is empty once the
    hole exists), but it records the hole's own cylinder faces. Along the hole's axis they
    run from where the drill enters the material to where it stopped, which is what
    SolidCraft's `to` needs. Only for axis-aligned holes, where a face's box gives its length.
    """
    r = _mm(diameter)
    if r is None or not direction:
        raise Skip("hole to a face without a plain diameter or direction")
    r /= 2.0
    ln = math.sqrt(_dot(direction, direction))
    u = [c / ln for c in direction] if ln else None
    if not u or sorted(abs(c) for c in u)[2] < 1 - 1e-9:
        raise Skip("hole to a face along an axis that is not X, Y or Z")
    k = max(range(3), key=lambda i: abs(u[i]))
    cyl = [f for f in x.get("faces") or [] if (f.get("surface") or {}).get("type") == "Cylinder"
           and f.get("bbox_mm")]
    ends = []
    for pos in positions:
        lo = hi = None
        for f in cyl:
            sf = f["surface"]
            if abs(sf.get("radius_mm", -1) - r) > 1e-3:
                continue
            a = sf.get("axis") or [0, 0, 0]
            if abs(abs(a[k]) - 1) > 1e-6:
                continue
            if any(abs(sf["origin"][i] - pos[i]) > 1e-3 for i in range(3) if i != k):
                continue
            box = f["bbox_mm"]
            for c in (box[0][k], box[1][k]):
                t = (c - pos[k]) * u[k]
                lo = t if lo is None else min(lo, t)
                hi = t if hi is None else max(hi, t)
        if lo is None or hi - lo < 1e-6:
            raise Skip("hole to a face: no recorded cylinder face at one of its points")
        at = lambda t: [round(pos[i] + (t * u[i] if i == k else 0.0), 9) for i in range(3)]
        ends.append((at(lo), at(hi)))
    return ends


def emit_hole(step, out, ctx):
    x = _x(step)
    p = x.get("props") or {}
    positions, d = _hole_positions(p), _unwrap(p.get("holeDiameter"))
    if not positions or not d:
        raise Skip("hole has no recorded position or diameter")
    params = {"diameter": d, "type": "simple"}
    # Fusion's hole types: 0 simple, 1 counterbore, 2 countersink.
    kind = p.get("holeType") or 0
    if kind == 1:
        cd, ch = _unwrap(p.get("counterboreDiameter")), _unwrap(p.get("counterboreDepth"))
        if not cd or not ch:
            raise Skip("counterbore has no recorded diameter or depth")
        params.update(type="counterbore", cb_diameter=cd, cb_depth=ch)
    elif kind == 2:
        cd, ca = _unwrap(p.get("countersinkDiameter")), _unwrap(p.get("countersinkAngle"))
        if not cd or not ca:
            raise Skip("countersink has no recorded diameter or angle")
        params.update(type="countersink", cs_diameter=cd, cs_angle=ca)
    elif kind != 0:
        raise Skip("hole type {} unknown".format(kind))
    # Tap types: 0 none, 1 clearance (a plain hole of that diameter), 2 tapped, 3 taper tapped.
    tap = p.get("holeTapType") or 0
    if tap == 2:
        des = ((p.get("tappedHoleInfo") or {}).get("threadDesignation") or "").strip()
        if des:
            params["thread"] = des
    elif tap not in (0, 1):
        raise Skip("taper tapped holes are not translated yet")
    direction = _unwrap(p.get("direction"))
    if direction:
        params["direction"] = direction
    ext = p.get("extentDefinition") or {}
    depth = _unwrap(ext.get("distance")) if isinstance(ext, dict) else None
    etype = ext.get("type") if isinstance(ext, dict) else None
    ends = None
    if depth:
        params["depth"] = depth
    elif etype == "OneSideToExtentDefinition":
        ends = _hole_ends(x, positions, d, direction)
    elif etype not in ("ThroughAllExtentDefinition", "AllExtentDefinition"):
        raise Skip("hole extent {} is not translated yet".format(etype))
    tip = _unwrap(p.get("tipAngle"))
    if depth and tip and not str(tip).startswith("180"):
        if params["type"] == "simple":
            params["type"] = "drilled"
        params["tip_angle"] = tip
    for i, pos in enumerate(positions):
        if ends:
            # Start where the hole enters the material and drill to where Fusion's stopped.
            out.append({"command": "solid.hole", "params": dict(params, position=ends[i][0],
                                                                to=ends[i][1])})
        else:
            out.append({"command": "solid.hole", "params": dict(params, position=pos)})
    return {"diameter": d, "type": params["type"], "thread": params.get("thread"),
            "holes": len(positions)}

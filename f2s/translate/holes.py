# SPDX-License-Identifier: Apache-2.0
"""Holes."""

from f2s.errors import Skip
from f2s.geometry.picks import range_along_axis
from f2s.geometry.vec import norm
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
    r = _mm(diameter) if not isinstance(diameter, (int, float)) else float(diameter)
    if r is None or not direction:
        raise Skip("hole to a face without a plain diameter or direction")
    r /= 2.0
    ln = norm(direction)
    u = [c / ln for c in direction] if ln else None
    if not u or sorted(abs(c) for c in u)[2] < 1 - 1e-9:
        raise Skip("hole to a face along an axis that is not X, Y or Z")
    k = max(range(3), key=lambda i: abs(u[i]))
    cyl = [
        f
        for f in x.get("faces") or []
        if (f.get("surface") or {}).get("type") == "Cylinder" and f.get("bbox_mm")
    ]
    ends = []
    for pos in positions:
        boxes = []
        for f in cyl:
            sf = f["surface"]
            if abs(sf.get("radius_mm", -1) - r) > 1e-3:
                continue
            a = sf.get("axis") or [0, 0, 0]
            if abs(abs(a[k]) - 1) > 1e-6:
                continue
            if any(abs(sf["origin"][i] - pos[i]) > 1e-3 for i in range(3) if i != k):
                continue
            boxes.append(f["bbox_mm"])
        span = range_along_axis(pos, u, k, boxes)
        if span is None or span[1] - span[0] < 1e-6:
            raise Skip("hole to a face: no recorded cylinder face at one of its points")
        lo, hi = span
        at = lambda t: [round(pos[i] + (t * u[i] if i == k else 0.0), 9) for i in range(3)]
        ends.append((at(lo), at(hi)))
    return ends


def _plane_hit(pos, u, plane):
    """Where the line from pos along u meets a plane {origin, normal}, or None."""
    n, o = plane.get("normal"), plane.get("origin")
    if not n or not o:
        return None
    dn = sum(u[i] * n[i] for i in range(3))
    if abs(dn) < 1e-9:
        return None
    t = sum((o[i] - pos[i]) * n[i] for i in range(3)) / dn
    return [round(pos[i] + t * u[i], 9) for i in range(3)] if t > 1e-9 else None


def _to_face_ends(p, x, positions, diameter, direction, kind):
    """[(entry, end)] per hole of a hole drilled "to" a face.

    Fusion's extent names the face (`toEntity`); where it is a plane, each hole ends where its
    axis meets it. A diameter given by a parameter is measured by Fusion's own value. A
    countersink or counterbore starts at its sketch point: its straight part, the only
    cylinder recorded, begins below the sink, inside the material. Otherwise the entry comes
    from the hole's cylinder faces as before.
    """
    dval = (p.get("holeDiameter") or {}).get("value")
    dmm = round(dval * 10.0, 9) if isinstance(dval, (int, float)) else diameter
    surf = (((p.get("extentDefinition") or {}).get("toEntity") or {}).get("face") or {}).get("surface") or {}
    u = None
    if direction:
        ln = norm(direction)
        u = [c / ln for c in direction] if ln else None
    hits = None
    if u and surf.get("type") == "Plane":
        hits = [_plane_hit(pos, u, surf) for pos in positions]
        if not all(hits):
            hits = None
    if hits and kind in ("countersink", "counterbore"):
        return [(pos, hit) for pos, hit in zip(positions, hits)]
    try:
        ends = _hole_ends(x, positions, dmm, direction)
    except Skip:
        if not hits:
            raise
        return [(pos, hit) for pos, hit in zip(positions, hits)]
    return [(a, hit) for (a, _b), hit in zip(ends, hits)] if hits else ends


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
        raise Skip(f"hole type {kind} unknown")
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
        ends = _to_face_ends(p, x, positions, d, direction, params["type"])
    elif etype not in ("ThroughAllExtentDefinition", "AllExtentDefinition"):
        raise Skip(f"hole extent {etype} is not translated yet")
    tip = _unwrap(p.get("tipAngle"))
    if depth and tip and not str(tip).startswith("180"):
        if params["type"] == "simple":
            params["type"] = "drilled"
        params["tip_angle"] = tip
    # 15 Dec (X-Belt-Tensioner Bohrung5/6): Fusion drills the bodies chosen in the feature;
    # without targets SolidCraft drills every body the hole meets, here an overlapping slider.
    from f2s.translate.extrude import _targets

    tg = _targets(step, ctx, twins="all")
    if tg:
        params["targets"] = tg
    for i, pos in enumerate(positions):
        if ends:
            # Start where the hole enters the material and drill to where Fusion's stopped.
            out.append({"command": "solid.hole", "params": dict(params, position=ends[i][0], to=ends[i][1])})
        else:
            out.append({"command": "solid.hole", "params": dict(params, position=pos)})
    return {"diameter": d, "type": params["type"], "thread": params.get("thread"), "holes": len(positions)}

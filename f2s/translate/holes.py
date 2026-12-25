# SPDX-License-Identifier: Apache-2.0
"""Holes."""

from f2s.errors import Skip
from f2s.geometry.picks import range_along_axis
from f2s.geometry.vec import norm
from f2s.model.values import _mm, _unwrap, _x


def _hole_positions(p, x=None):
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
    if pos and not items and isinstance(pd, dict) and pd.get("type") == "SketchPointsHolePositionDefinition":
        # 21 Dec (DachFensterStuff Bohrung1): some extracts list no sketch points, only the first
        # position; the second hole was left out without a word. The hole's own faces are recorded.
        found = _points_from_faces(p, x, pos)
        if found:
            return found
    return [pos] if pos else []


def _points_from_faces(p, x, pos):
    """The hole's points from its cylinder faces of the hole diameter, axis along the hole's
    direction, cut with the plane through `position` across that direction. None if unclear."""
    d = _mm(_unwrap(p.get("holeDiameter")))
    direction = _unwrap(p.get("direction"))
    if not x or not d or not direction or not norm(direction):
        return None
    ln = norm(direction)
    u = [c / ln for c in direction]
    pts = []
    for f in x.get("faces") or []:
        sf = f.get("surface") or {}
        if sf.get("type") != "Cylinder" or abs(sf.get("radius_mm", -1) - d / 2.0) > 1e-6:
            continue
        o, a = sf.get("origin"), sf.get("axis")
        if not (isinstance(o, list) and isinstance(a, list) and norm(a)):
            continue
        if abs(abs(sum(a[i] * u[i] for i in range(3))) / norm(a) - 1) > 1e-9:
            continue
        t = sum((pos[i] - o[i]) * u[i] for i in range(3))
        q = [round(o[i] + t * u[i], 9) for i in range(3)]
        if not any(sum((q[i] - r[i]) ** 2 for i in range(3)) < 1e-12 for r in pts):
            pts.append(q)
    if not pts or not any(sum((q[i] - pos[i]) ** 2 for i in range(3)) < 1e-8 for q in pts):
        return None  # the recorded position must be one of them, else the faces mean something else
    first = next(q for q in pts if sum((q[i] - pos[i]) ** 2 for i in range(3)) < 1e-8)
    return [first] + [q for q in pts if q is not first]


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
    # 18 Dec (TopPlate Hole1): Fusion drills nothing at a point where the material is already
    # gone (289 points, 287 bores). Such a point is left out, but only as many as the bores
    # Fusion is short of; any other gap still means the record is incomplete.
    spare = max(0, len(positions) - x["face_count"]) if isinstance(x.get("face_count"), int) else 0
    if spare and len(cyl) != x["face_count"]:
        spare = 0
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
            if spare:
                spare -= 1
                ends.append(None)
                continue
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
    if hits:
        return [(e[0], hit) for e, hit in zip(ends, hits) if e]
    return [e for e in ends if e]


def _inside_any(pt, boxes, tol=1e-3):
    return any(all(b[0][i] - tol <= pt[i] <= b[1][i] + tol for i in range(3)) for b in boxes)


def _from_sketch_frame(step, p, positions, ctx):
    """Hole points (and direction) from the sketch where it stands in the rebuild, or None.

    17 Dec (ParallelAnschlag, Bohrung1 in Schraubenfixierung): `direction` is in the component's
    own axes ([1, 0, 0], while the placement turns that to +Y and the sketch faces Y), so the
    hole was drilled sideways. The direction is turned by the placement where only the turned
    one is along the sketch normal. The points come from the sketch in the rebuild where they
    lie in Fusion's bodies after the step and the recorded `world` points do not.
    """
    from f2s.geometry.frames import frame_normal, to_world
    from f2s.translate.sketch import IDENTITY_ROWS, placement_rows

    pd = p.get("holePositionDefinition") or {}
    items = ((pd.get("sketchPoints") or {}).get("items") or []) if isinstance(pd, dict) else []
    rows = placement_rows(step.get("parent_component"), ctx)
    if not items or len(items) != len(positions) or rows is None or rows == IDENTITY_ROWS:
        return None
    pts = []
    for it in items:
        fr = (ctx.get("frames") or {}).get(it.get("sketch")) if isinstance(it, dict) else None
        at = it.get("at") if isinstance(it, dict) else None
        if not isinstance(fr, dict) or not isinstance(at, list) or len(at) < 2:
            return None
        pts.append([round(v, 9) for v in to_world(fr, at)])
    boxes = [b["bbox_mm"] for b in step.get("bodies_after") or [] if isinstance(b, dict) and b.get("bbox_mm")]
    use_pts = all(_inside_any(q, boxes) for q in pts) and not all(_inside_any(q, boxes) for q in positions)
    direction = _unwrap(p.get("direction"))
    turned_dir = False
    if direction:
        fr = (ctx.get("frames") or {}).get(items[0].get("sketch"))
        n = frame_normal(fr)
        turned = [sum(rows[i][k] * direction[k] for k in range(3)) for i in range(3)]

        def along(v):
            ln = norm(v) or 1.0
            return abs(abs(sum(v[i] * n[i] for i in range(3))) / ln - 1) < 1e-6

        if not along(direction) and along(turned):
            direction = [round(v, 12) for v in turned]
            turned_dir = True
    if not use_pts and not turned_dir:
        return None
    return (pts if use_pts else positions), direction


def emit_hole(step, out, ctx):
    x = _x(step)
    p = x.get("props") or {}
    positions, d = _hole_positions(p, x), _unwrap(p.get("holeDiameter"))
    moved = _from_sketch_frame(step, p, positions, ctx) if positions else None
    if moved:
        positions = moved[0]
    elif positions:
        from f2s.translate.sketch import placed_points

        positions = placed_points(positions, step, ctx, direction=_unwrap(p.get("direction")))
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
            # 25 Dec (PrinterInABox, three M3 holes): Fusion models a tapped hole at the
            # thread's minor diameter (M3: 2.529 mm); SolidCraft takes the tap drill and refuses
            # anything larger than the standard one (M3x0.5: 2.5 mm). Drill the standard size.
            import re

            m = re.match(r"^M(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)", des)
            dv = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(mm)?\s*$", str(d))
            if m and dv:
                drill = float(m.group(1)) - float(m.group(2))
                if float(dv.group(1)) > drill + 1e-9:
                    params["diameter"] = f"{drill:g} mm"
    elif tap not in (0, 1):
        raise Skip("taper tapped holes are not translated yet")
    direction = moved[1] if moved else _unwrap(p.get("direction"))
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
    hpd = p.get("holePositionDefinition")
    pdef = hpd.get("type") if isinstance(hpd, dict) else None
    if direction and pdef in ("SketchPointsHolePositionDefinition", "SketchPointHolePositionDefinition"):
        # 18 Dec (SchubladenVerschraubungsjig Bohrung3): Fusion measures depth and counterbore
        # depth from the sketch point; SolidCraft by default from the face the hole first meets,
        # 3.9 mm further in where the point lies outside the body, so the counterbore went deeper
        params["measure_from"] = "position"
        if not depth and not ends and etype in ("ThroughAllExtentDefinition", "AllExtentDefinition"):
            # 21 Dec (DewaltTauchsägeSchieneSystem Endstück Hole1): Fusion drills Through All
            # from the sketch point on, along the direction only. A point inside the body made
            # SolidCraft start at the entry face behind it, 5 mm more hole. The pipeline drops
            # from_position again where the point lies on a face (SolidCraft refuses it there).
            params.pop("measure_from")
            params["from_position"] = True
    if ends:
        # Start where the hole enters the material and drill to where Fusion's stopped (points
        # where Fusion drilled nothing are not in `ends`).
        for start, stop in ends:
            out.append({"command": "solid.hole", "params": dict(params, position=start, to=stop)})
    else:
        for pos in positions:
            out.append({"command": "solid.hole", "params": dict(params, position=pos)})
    res = {
        "diameter": d,
        "type": params["type"],
        "thread": params.get("thread"),
        "holes": len(ends or positions),
    }
    if moved:
        res["positions_from"] = "sketch in the rebuild"
    return res


def counterbore_as_cut(cmds):
    """The counterbore holes of `cmds` as a cylinder cut plus a plain hole, or None if none.

    21 Dec (SSC-StaubsaugerKabelClip Bohrung1): Fusion measures the counterbore depth from the
    sketch point even where the material only starts behind it, so the counterbore cuts only
    the curved flanks beside the axis. SolidCraft refuses such a counterbore ("ends at or above
    the face it enters"). The same shape: a cylinder of the counterbore from the point along
    the hole's direction, then the hole without counterbore, its depth still from the point.
    """
    out, changed = [], False
    for c in cmds:
        p = c.get("params") or {}
        if (
            c.get("command") != "solid.hole"
            or p.get("type") != "counterbore"
            or p.get("measure_from") != "position"
            or not p.get("direction")
            or "to" in p
        ):
            out.append(c)
            continue
        cyl = {
            "diameter": p["cb_diameter"],
            "height": p["cb_depth"],
            "base": p["position"],
            "axis": p["direction"],
            "operation": "cut",
        }
        if p.get("targets"):
            cyl["targets"] = p["targets"]
        out.append({"command": "solid.cylinder", "params": cyl})
        hole = {k: v for k, v in p.items() if k not in ("cb_diameter", "cb_depth")}
        hole["type"] = "drilled" if hole.get("tip_angle") else "simple"
        out.append({"command": "solid.hole", "params": hole})
        changed = True
    return out if changed else None

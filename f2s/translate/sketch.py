# SPDX-License-Identifier: Apache-2.0
"""Sketches: curves, texts, constraints, profiles."""

import json
import math
import os
import re
import subprocess

from f2s.config import SPLINE_POINTS, TEXT_SPLINE_POINTS
from f2s.errors import Skip
from f2s.geometry.frames import ORIGIN_PLANES, PLANE_FRAMES, _same_frame, plane_frame
from f2s.geometry.vec import cross


def sketch_name(fusion_name, ctx):
    """The name a sketch gets in the script: Fusion's own, unique within the design.

    The engine numbers unnamed sketches Sketch1, Sketch2, ... and counting our own
    sketch.create calls used to predict those names. A Fusion state imported as STEP brings
    sketches of its own, which take numbers too: every feature after it then named the wrong
    sketch ("5 profiles are listed, but Sketch5 has 2"). An explicit name cannot shift. A
    Fusion name of the engine's own form gets a suffix, so it never meets an imported sketch.
    """
    used = ctx.setdefault("sketch_names", set())
    base = str(fusion_name or "Sketch").strip() or "Sketch"
    if re.fullmatch(r"Sketch\d+", base):
        base += " (Fusion)"
    name, k = base, 1
    while name in used:
        k += 1
        name = f"{base} ({k})"
    used.add(name)
    return name


def _ellipse_axis_from_lines(c, curves):
    """An ellipse whose orientation Fusion did not report, oriented by its axis lines.

    Fusion draws an ellipse with its two axes as construction lines through the centre. The
    one as long as the major diameter gives the direction of the major axis. Any other curve,
    or an ellipse without such a line, comes back unchanged.
    """
    if c.get("type") != "ellipse" or not c.get("orientation_unrecorded"):
        return c
    ctr, a = c.get("center"), c.get("major_radius_mm")
    if not ctr or not a or not c.get("minor_radius_mm"):
        return c
    hits = []
    for ln in curves:
        if ln.get("type") != "line" or not ln.get("construction") or not ln.get("start") or not ln.get("end"):
            continue
        (x0, y0), (x1, y1) = ln["start"][:2], ln["end"][:2]
        mid = ((x0 + x1) / 2.0, (y0 + y1) / 2.0)
        length = math.hypot(x1 - x0, y1 - y0)
        tol = 1e-6 * max(1.0, a)
        if abs(mid[0] - ctr[0]) < tol and abs(mid[1] - ctr[1]) < tol and abs(length - 2 * a) < tol:
            hits.append(((x1 - x0) / length, (y1 - y0) / length))
    if len(hits) != 1:
        return c
    ux, uy = hits[0]
    fixed = {k: v for k, v in c.items() if k != "orientation_unrecorded"}
    fixed["major_end"] = [round(ctr[0] + a * ux, 9), round(ctr[1] + a * uy, 9)]
    return fixed


IDENTITY_ROWS = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]


def placement_rows(comp, ctx):
    """Rows (3x4, mm) of where `comp` is placed now, the identity for the root or a component
    not placed yet; None when it has several placements (no single answer)."""
    if not comp:
        return IDENTITY_ROWS
    mats = {
        tuple(round(v, 9) for v in m)
        for c, m in (ctx.get("placements") or {}).values()
        if c == comp and isinstance(m, list) and len(m) == 16
    }
    if not mats:
        return IDENTITY_ROWS
    if len(mats) != 1:
        return None
    m = list(next(iter(mats)))
    return [m[0:3] + [m[3] * 10.0], m[4:7] + [m[7] * 10.0], m[8:11] + [m[11] * 10.0]]


def component_placement(comp, ctx):
    """Rows (3x4, mm) of where `comp` is placed, or None for the root and a component at the
    origin.

    A component placed several times: the first placement, unless one of them is at the origin.
    17 Dec (SchubladenschrankHochEinReihig, ConnectionNegative in four placements of
    HochMitMittelQuerboden): drawn at the origin, its extrude matched none of Fusion's four
    copies, so the twins step (f2s.twins) had no copy to start from; drawn in one placement,
    the others are copied from it."""
    if not comp:
        return None
    mats = []
    for c, m in (ctx.get("placements") or {}).values():
        if c == comp and isinstance(m, list) and len(m) == 16:
            t = tuple(round(v, 9) for v in m)
            if t not in mats:
                mats.append(t)
    if not mats:
        return None
    ident = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]

    def rows_of(m):
        return [list(m[0:3]) + [m[3] * 10.0], list(m[4:7]) + [m[7] * 10.0], list(m[8:11]) + [m[11] * 10.0]]

    def is_ident(rows):
        return all(abs(a - b) < 1e-9 for r, q in zip(rows, ident) for a, b in zip(r, q))

    all_rows = [rows_of(m) for m in mats]
    if any(is_ident(r) for r in all_rows):
        return None
    return all_rows[0]


def placed_points(pts, step, ctx, tol=1e-3, direction=None):
    """Points recorded in a component's own coordinates, moved to where the component is
    built; unchanged where they already lie on Fusion's bodies or the moved ones do not.

    17 Dec (SchubladenschrankHochEinReihig, Flächen versetzen1 in HochMitMittelQuerboden, four
    placements): the face point x = 497.5 is in the component's coordinates; the rebuild has the
    component's first placement 117 mm further in -X. Checked against the boxes of Fusion's
    bodies before the step, as some records are in the design's coordinates.

    24 Dec (BohrerSortierer Bohrung1 in Schubladenauszug, moved 7.5 mm by a slider joint): the
    recorded point x = -7.5 lies on the side of the moved drawer's box, so both it and the moved
    point counted as on the bodies and the hole stayed on the edge, half drilled. With a hole
    `direction`, a tie goes to the points that lie further inside across the hole."""
    rows = component_placement(step.get("parent_component"), ctx)
    if not rows or not pts:
        return pts
    boxes = [b["bbox_mm"] for b in ctx.get("fusion_bodies") or [] if isinstance(b, dict) and b.get("bbox_mm")]

    def on(q):
        return any(all(b[0][i] - tol <= q[i] <= b[1][i] + tol for i in range(3)) for b in boxes)

    moved = [[round(sum(rows[i][k] * q[k] for k in range(3)) + rows[i][3], 9) for i in range(3)] for q in pts]
    if all(on(q) for q in moved) and not all(on(q) for q in pts):
        return moved
    if direction and all(on(q) for q in moved) and all(on(q) for q in pts):
        # the direction is in the component's axes too: turned like the moved points
        turned = [sum(rows[i][k] * direction[k] for k in range(3)) for i in range(3)]
        axes = [i for i in range(3) if abs(turned[i]) < 1e-9]
        if axes and len(axes) < 3:

            def margin(q):
                # the depth of q inside the boxes holding it, across the hole only
                return max(
                    (
                        min(min(q[i] - b[0][i], b[1][i] - q[i]) for i in axes)
                        for b in boxes
                        if all(b[0][i] - tol <= q[i] <= b[1][i] + tol for i in range(3))
                    ),
                    default=-1.0,
                )

            if all(margin(q) <= tol for q in pts) and all(margin(q) > tol for q in moved):
                return moved
    return pts


def _placed_frame(frame, rows):
    def turn(v):
        return [round(sum(rows[i][k] * v[k] for k in range(3)), 12) for i in range(3)]

    o = frame["origin"]
    origin = [round(sum(rows[i][k] * o[k] for k in range(3)) + rows[i][3], 9) for i in range(3)]
    return dict(frame, origin=origin, x_dir=turn(frame["x_dir"]), y_dir=turn(frame["y_dir"]))


def emit_sketch(step, out, ctx):
    sk = step.get("sketch") or {}
    owner = step.get("parent_component")  # (`step` is reused below for a spline's step size)
    plane = (sk.get("plane") or {}).get("name")
    if plane in ORIGIN_PLANES:
        spec = plane
        # Fusion's sketch axes on an origin plane depend on the design's up direction: in a
        # Z-up design its XZ sketch runs x along -Z and y along -X, which SolidCraft's "XZ" does
        # not. The curves are in Fusion's sketch coordinates, so naming the plane turned the
        # part 90 degrees about Y. Where the frames differ, give Fusion's frame instead.
        own = plane_frame(sk)
        if own and not _same_frame(own, PLANE_FRAMES[plane]):
            spec = own
    else:
        spec = plane_frame(sk)
        if spec is None:
            raise Skip(
                "sketch is on {} and carries no usable coordinate frame".format(plane or "an unnamed plane")
            )

    ctx.setdefault("sketch_base_spec", {})[sk.get("name")] = spec
    ctx.setdefault("sketch_placed", {})[sk.get("name")] = placement_rows(owner, ctx)
    placed = component_placement(owner, ctx)
    if placed:
        # 15 Dec (TopPlate): Fusion records a sketch inside a component in that component's own
        # coordinates; the rebuild works in the design's. With the component placed once, the
        # sketch plane goes where the placement puts it (the 2D curves stay as they are).
        spec = _placed_frame(spec if isinstance(spec, dict) else PLANE_FRAMES[spec], placed)

    first_cmd = len(out)
    ctx.setdefault("sketch_recs", {})[sk.get("name")] = sk
    ctx.setdefault("plane_specs", {})[sk.get("name")] = spec
    name = sketch_name(sk.get("name"), ctx)
    out.append({"command": "sketch.create", "params": {"plane": spec, "name": name}})
    # Features name their sketch, because the last one drawn is not always the one they use.
    ctx.setdefault("sc_sketch", {})[sk.get("name")] = name

    curves = sk.get("curves") or []
    if not curves:
        if sk.get("texts"):
            # A sketch that holds only text: nothing to draw now, the text is drawn as its
            # outline when a feature uses it.
            del out[first_cmd:]
            ctx["sc_sketch"].pop(sk.get("name"), None)
            ctx["sketches"].add(sk.get("name"))
            return {"curves_made": 0, "texts": len(sk["texts"])}
        if not sk.get("profile_count") and len(sk.get("points") or []) <= 1:
            # 18 Dec (VisionPlates Skizze1, Kabeldurchfuehrung Skizze2): a sketch that holds only
            # its origin point is empty in Fusion too. An empty sketch on the same plane is the
            # faithful rebuild, so later edits find it where the user left it.
            ctx["sketches"].add(sk.get("name"))
            return {"curves_made": 0, "empty": True}
        raise Skip("sketch has no readable curves")

    made = 0
    unsupported = {}
    # SolidCraft names sketch curves predictably and per type -- l1, l2 for lines, c1 for
    # circles, a1 for arcs -- and addresses their points as "l1.start", "c1.center". Counting
    # as we emit therefore tells us the id of every curve without having to read anything back,
    # which is what lets a constraint be written in the same script that creates its operands.
    seq = {"line": 0, "circle": 0, "arc": 0}
    prefix = {"line": "l", "circle": "c", "arc": "a"}
    ids = {}  # Fusion entity token -> SolidCraft curve id
    drawn = []  # ids of the curves that are not construction geometry, in order

    curves = [_ellipse_axis_from_lines(c, curves) for c in curves]
    for c in curves:
        kind = c.get("type")
        cons = bool(c.get("construction"))
        try:
            if (
                kind == "line"
                and c.get("start")
                and c.get("end")
                and math.hypot(c["start"][0] - c["end"][0], c["start"][1] - c["end"][1]) < 1e-7
            ):
                # 20 Dec (Curved_pipe_internal_weld Skizze1): a line of zero length, which
                # SolidCraft takes as the end of the sketch; every later curve was refused
                raise ValueError("zero-length line")
            elif kind == "line" and c.get("start") and c.get("end"):
                out.append(
                    {
                        "command": "sketch.line",
                        "params": {"points": [c["start"], c["end"]], "construction": cons},
                    }
                )
            elif kind == "circle" and c.get("center") and c.get("radius_mm") is not None:
                out.append(
                    {
                        "command": "sketch.circle.center",
                        "params": {"center": c["center"], "radius": c["radius_mm"], "construction": cons},
                    }
                )
            elif kind == "arc" and c.get("center") and c.get("start") and c.get("end"):
                out.append(
                    {
                        "command": "sketch.arc.center_point",
                        "params": {
                            "center": c["center"],
                            "start": c["start"],
                            "end": c["end"],
                            "construction": cons,
                        },
                    }
                )
            elif kind in ("fitted_spline", "fixed_spline", "control_spline") and exact_spline(
                c, frame_2d=True
            ):
                # The curve itself: a clamped uniform B-spline of degree 3 or 5 without weights is
                # exactly what SolidCraft's control point spline of that degree draws. A fit through
                # samples only came close (VentilMotor: a region 0.3 mm2 off, so its profile was
                # not found again).
                deg, cps = exact_spline(c, frame_2d=True)
                cmd = "sketch.spline.control_point_5" if deg == 5 else "sketch.spline.control_point"
                out.append({"command": cmd, "params": {"points": cps, "construction": cons}})
            elif kind in ("fitted_spline", "fixed_spline", "control_spline", "conic") and c.get("samples"):
                # Crosslink 2026-11-15 (schema 18): points Fusion measured along the curve. A
                # fit spline through them follows the real shape closely; the original's own
                # control points would need knots and weights the target's spline does not take.
                pts = [q for q in c["samples"] if q]
                # 400 fit points per spline made the engine take minutes per build on logo
                # sketches; 33 evenly spread ones keep the shape (ends always included).
                if len(pts) > SPLINE_POINTS:
                    step = (len(pts) - 1) / float(SPLINE_POINTS - 1)
                    pts = [pts[int(round(k * step))] for k in range(SPLINE_POINTS)]
                if any(len(q) != 2 for q in pts):
                    raise ValueError("spline leaves the sketch plane")
                prm = {"points": pts, "construction": cons}
                if len(pts) > 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-7:
                    prm = {"points": pts[:-1], "periodic": True, "construction": cons}
                out.append({"command": "sketch.spline.fit_point", "params": prm})
            elif kind == "fitted_spline" and c.get("points"):
                pts = [p for p in c["points"] if p]
                if len(pts) < 2:
                    raise ValueError("too few points")
                out.append(
                    {"command": "sketch.spline.fit_point", "params": {"points": pts, "construction": cons}}
                )
            elif (
                kind == "ellipse"
                and c.get("center")
                and c.get("major_end")
                and c.get("minor_radius_mm")
                and not c.get("orientation_unrecorded")
                and not c.get("axis_labels_suspect")
            ):
                out.append(
                    {
                        "command": "sketch.ellipse",
                        "params": {
                            "center": c["center"],
                            "major": c["major_end"],
                            "minor_radius": c["minor_radius_mm"],
                            "axes": False,
                            "construction": cons,
                        },
                    }
                )
            elif kind == "ellipse":
                raise ValueError("ellipse needs major/minor axes that were not captured")
            else:
                raise ValueError("no mapping")
            made += 1
            if kind in seq:
                seq[kind] += 1
                tok = c.get("token")
                if tok:
                    ids[tok] = f"{prefix[kind]}{seq[kind]}"
                if not cons:
                    drawn.append(f"{prefix[kind]}{seq[kind]}")
        except Exception as e:
            unsupported[kind] = unsupported.get(kind, 0) + 1
            del e

    if not made:
        raise Skip(
            "no curve in this sketch could be translated ({})".format(
                ", ".join(f"{v}x{k}" for k, v in unsupported.items()) or "empty"
            )
        )

    ctx["sketches"].add(sk.get("name"))
    ctx.setdefault("fusion_frames", {})[sk.get("name")] = plane_frame(sk)
    ctx.setdefault("curve_bounds", {})[sk.get("name")] = curve_bounds(curves)
    ctx.setdefault("sketch_cmds", {})[sk.get("name")] = list(out[first_cmd:])
    ctx.setdefault("curve_ids", {})[sk.get("name")] = dict(ids)
    ctx.setdefault("drawn_curves", {})[sk.get("name")] = list(drawn)
    ctx.setdefault("frames", {})[sk.get("name")] = spec if isinstance(spec, dict) else PLANE_FRAMES.get(spec)
    remember_version(sk.get("name"), ctx, owner)

    extra = {}
    if ctx.get("constraints"):
        extra = emit_sketch_relations(sk, ids, out)
    return (
        dict({"curves_made": made}, **extra)
        if not unsupported
        else dict({"curves_made": made, "curves_skipped": unsupported}, **extra)
    )

    return {"curves_made": made, "curves_skipped": unsupported} if unsupported else {"curves_made": made}


# Fusion constraint name -> SolidCraft command, for the ones that take two operands the same way.
CONSTRAINT_CMDS = {
    "parallel": "sketch.constraint.parallel",
    "perpendicular": "sketch.constraint.perpendicular",
    "collinear": "sketch.constraint.collinear",
    "concentric": "sketch.constraint.concentric",
    "equal": "sketch.constraint.equal",
    "tangent": "sketch.constraint.tangent",
    "symmetry": "sketch.constraint.symmetry",
    "midpoint": "sketch.constraint.midpoint",
}

# Dimension class name -> the kind of dimension to place.
DIMENSION_KINDS = {
    "linear": "distance",
    "offset": "distance",
    "lineardiameter": "diameter",
    "radial": "radius",
    "diameter": "diameter",
    "angular": "angle",
    "distancebetweenlines": "distance",
    "distancebetweenpointandline": "distance",
}


def emit_sketch_relations(sk, ids, out):
    """Re-apply Fusion's constraints and dimensions to the curves just created.

    Without these the geometry lands in the right place but holds no relationships, so changing a
    parameter moves nothing in the sketch. With them, a dimension driven by "width" still drives
    the part. Coincidence is left to the curve commands, which already join points that meet;
    re-stating it would only risk an over-constrained sketch for no gain.
    """
    made = {"constraints": 0, "dimensions": 0, "skipped": 0}

    for k in sk.get("constraints") or []:
        cmd = CONSTRAINT_CMDS.get((k.get("type") or "").lower())
        refs = [ids.get(t) for t in (k.get("refs") or [])]
        refs = [r for r in refs if r]
        if not cmd or len(refs) < 2:
            made["skipped"] += 1
            continue
        out.append({"command": cmd, "params": {"a": refs[0], "b": refs[1]}})
        made["constraints"] += 1

    for d in sk.get("dimensions") or []:
        kind = DIMENSION_KINDS.get((d.get("type") or "").lower())
        refs = [ids.get(t) for t in (d.get("refs") or [])]
        refs = [r for r in refs if r]
        value = d.get("expression")
        if not kind or not refs or not value:
            made["skipped"] += 1
            continue
        params = {"entities": refs[:2], "type": kind, "value": value}
        out.append({"command": "sketch.dimension", "params": params})
        made["dimensions"] += 1

    return {"relations": made} if (made["constraints"] or made["dimensions"]) else {}


# ---------------------------------------------------------------------------
# features
# ---------------------------------------------------------------------------


def curve_bounds(curves):
    """2D extent of a sketch's curves in sketch coordinates (mm), or None."""
    xs, ys = [], []
    for c in curves:
        r = c.get("radius_mm") or 0.0
        ctr = c.get("center")
        if ctr and c.get("type") in ("circle", "arc"):
            if not r and c.get("start"):
                r = math.hypot(c["start"][0] - ctr[0], c["start"][1] - ctr[1])
            xs += [ctr[0] - r, ctr[0] + r]
            ys += [ctr[1] - r, ctr[1] + r]
        for k in ("start", "end"):
            if c.get(k):
                xs.append(c[k][0])
                ys.append(c[k][1])
        # 17 Dec (MagnetConnection: a profile bounded by a spline and a conic lay outside the
        # box of the lines, so its centroid was taken for model coordinates): splines and conics
        # carry their sample points
        for q in (c.get("points") or []) + (c.get("samples") or []):
            if q:
                xs.append(q[0])
                ys.append(q[1])
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def profile_point(prof, ctx):
    """The 2D pick point of a profile, in its sketch's coordinates.

    Crosslink 2026-11-15. The extractor's `point` is `modelToSketchSpace(centroid)`, but Fusion
    returns a profile's centroid and bounding box in SKETCH space for most sketches (1,624 of
    1,740 profiles on rotated sketches across the hub have z == 0 there), so the conversion is
    applied to a point that is already local and lands somewhere else: every sketch off XY gave
    "unknown profile". The raw `centroid_model` is kept in the timeline, so the right point can
    be recovered here without going back to Fusion: test both readings against where the
    sketch's curves actually are and take the one that fits.
    """
    pt = prof.get("point")
    c = prof.get("centroid_model")
    if not c or len(c) < 3:
        return pt
    name = prof.get("sketch")
    frame = (ctx.get("fusion_frames") or {}).get(name)
    bounds = (ctx.get("curve_bounds") or {}).get(name)
    bb = prof.get("bbox_model") or [c, c]

    def inside(q, tol):
        return bounds is None or (
            bounds[0] - tol <= q[0] <= bounds[2] + tol and bounds[1] - tol <= q[1] <= bounds[3] + tol
        )

    tol = 1e-3 + (0.01 * max(bounds[2] - bounds[0], bounds[3] - bounds[1]) if bounds else 0.0)

    # reading A: the values are already sketch coordinates
    a_ok = all(abs(q[2]) < 1e-6 for q in [c] + list(bb)) and inside(c, tol)
    a_pt = [round(c[0], 9), round(c[1], 9)]

    # reading B: the values are model coordinates and must be projected onto the sketch plane
    b_ok, b_pt = False, None
    if frame:
        o, x, y = frame["origin"], frame["x_dir"], frame["y_dir"]
        n = cross(x, y)

        def local(q):
            d = [q[i] - o[i] for i in range(3)]
            return (
                sum(d[i] * x[i] for i in range(3)),
                sum(d[i] * y[i] for i in range(3)),
                sum(d[i] * n[i] for i in range(3)),
            )

        lc = local(c)
        b_pt = [round(lc[0], 9), round(lc[1], 9)]
        b_ok = all(abs(local(q)[2]) < 1e-4 for q in [c] + list(bb)) and inside(lc, tol)

    if a_ok and not b_ok:
        return a_pt
    if b_ok and not a_ok:
        return b_pt
    if a_ok and b_ok:
        return a_pt
    return pt or a_pt


def target_profiles(name, ctx):
    """The profiles SolidCraft itself finds in a translated sketch (index, area, centroid).

    Crosslink 2026-11-15. Builds the sketch on its own with the CLI and asks `sketch.inspect`.
    Cached per sketch; None when no CLI is at hand or the sketch does not build alone.
    """
    cache = ctx.setdefault("target_profiles", {})
    # Keyed by the translated sketch, not the Fusion name: every component of an assembly may
    # have its own "Skizze1", and the maps above always hold the latest one. Keyed by name, the
    # first Skizze1's regions answered for all later ones (ParallelAnschlag: 21 extrudes fell
    # back to points, which picked the same region twice).
    key = (name, (ctx.get("sc_sketch") or {}).get(name), len((ctx.get("sketch_cmds") or {}).get(name) or ()))
    if key in cache:
        return cache[key]
    cache[key] = None
    cli, cmds = ctx.get("cli"), (ctx.get("sketch_cmds") or {}).get(name)
    if not cli or not cmds:
        return None
    import tempfile

    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"commands": cmds + [{"command": "sketch.inspect", "params": {}}]}, fh)
        p = subprocess.run(
            [cli, "run", tmp, "--results"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            cwd=os.path.dirname(cli) or None,
        )
        res = json.loads(p.stdout)
        res = res.get("results", res) if isinstance(res, dict) else res
        last = res[-1]
        last = last.get("result", last) if isinstance(last, dict) else last
        cache[key] = last.get("profiles")
    except Exception:
        cache[key] = None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return cache[key]


# 17 Dec: what the translation knows of a sketch, keyed by its Fusion name. Every component of
# an assembly may have its own "Skizze1", and these maps always hold the latest one.
SKETCH_MAPS = (
    "sketch_recs",
    "plane_specs",
    "sc_sketch",
    "fusion_frames",
    "curve_bounds",
    "sketch_cmds",
    "curve_ids",
    "drawn_curves",
    "frames",
    "sketch_base_spec",
    "sketch_placed",
)


def remember_version(name, ctx, component=None):
    """Keep this translated sketch, so a later feature can reach it after a namesake came."""
    ver = {m: ctx[m][name] for m in SKETCH_MAPS if name in (ctx.get(m) or {})}
    ctx.setdefault("sketch_versions", {}).setdefault(name, []).append((component, ver))


def own_component_sketches(component, ctx):
    """Make each sketch name stand for the sketch of `component` where a later namesake in
    another component took the name over; returns [(name, latest)] to put back after the step.

    17 Dec (ParallelAnschlag, Drehen2 in Schraubenfixierung): Fusion names sketches per
    component, so a feature's "Skizze1" is the one of its own component. FixierRing drew a
    Skizze1 after Schraubenfixierung's, and the revolve took its axis from FixierRing's sketch.
    """
    back = []
    if not component:
        return back
    for name, versions in (ctx.get("sketch_versions") or {}).items():
        if len(versions) < 2 or versions[-1][0] == component:
            continue
        own = [v for c, v in versions if c == component]
        if own:
            use_version(name, own[-1], ctx)
            back.append((name, versions[-1][1]))
    return back


def use_version(name, ver, ctx):
    """Make one kept translation of a sketch the one its Fusion name stands for."""
    for m, v in ver.items():
        ctx.setdefault(m, {})[name] = v


def _referenced_sketches(step):
    """Fusion sketch names a feature step refers to (its profiles, axis, path ...)."""
    out = set()

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k == "sketch" and isinstance(x, str):
                    out.add(x)
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(step)
    return out


def replace_moved_sketches(step, out, ctx):
    """Draw again, where its component is now, a sketch this step uses whose component moved
    since it was drawn; returns the names drawn again.

    17 Dec (ParallelAnschlag, Drehen2): Schraubenfixierung's Skizze1 was drawn at y = -60 mm;
    Starr 3 and Position7 then moved the component, and in Fusion the sketch went along. In
    SolidCraft a sketch stays where it was drawn, so the revolve came out 140 mm off. The copy
    holds the same curves on the moved plane and from then on stands for the name."""
    comp = step.get("parent_component")
    now = placement_rows(comp, ctx)
    if now is None:
        return []
    done = []
    for name in sorted(_referenced_sketches(step)):
        then = (ctx.get("sketch_placed") or {}).get(name)
        base = (ctx.get("sketch_base_spec") or {}).get(name)
        cmds = (ctx.get("sketch_cmds") or {}).get(name)
        versions = (ctx.get("sketch_versions") or {}).get(name) or []
        if then is None or base is None or not cmds or not any(c == comp for c, _v in versions):
            continue
        if all(abs(a - b) < 1e-6 for r, q in zip(now, then) for a, b in zip(r, q)):
            continue
        if cmds[0].get("command") != "sketch.create" or any(
            c.get("command") == "timeline.edit" for c in cmds
        ):
            continue  # a sketch on a face follows the face, not the placement
        if not isinstance(base, str) and not (isinstance(base, dict) and "origin" in base):
            continue
        spec = base
        if not all(abs(a - b) < 1e-9 for r, q in zip(now, IDENTITY_ROWS) for a, b in zip(r, q)):
            spec = _placed_frame(base if isinstance(base, dict) else PLANE_FRAMES[base], now)
        sc = sketch_name(name, ctx)
        first = dict(cmds[0], params=dict(cmds[0]["params"], plane=spec, name=sc))
        copy = [first] + [dict(c) for c in cmds[1:]]
        out.extend(copy)
        ctx.setdefault("plane_specs", {})[name] = spec
        ctx.setdefault("frames", {})[name] = spec if isinstance(spec, dict) else PLANE_FRAMES.get(spec)
        ctx.setdefault("sc_sketch", {})[name] = sc
        ctx.setdefault("sketch_cmds", {})[name] = copy
        ctx["sketch_placed"][name] = now
        remember_version(name, ctx, comp)
        done.append(name)
    return done


def _match_in_older_namesake(name, profs, kept, ctx):
    """Profile indices in an earlier sketch of the same Fusion name, or None.

    17 Dec (Schleifauflage45Grad: Filz's extrude takes its profile from Schleifauflage's
    Skizze1, while Brett and Dogs each drew a Skizze1 after it): when the latest sketch of the
    name has no region of the profile's area and centroid, the earlier ones are tried, latest
    first. The one that has it stands for the name during this step (`sketch_override`; the
    pipeline puts the latest back afterwards).
    """
    versions = [v for _c, v in (ctx.get("sketch_versions") or {}).get(name) or []]
    if len(versions) < 2:
        return None
    for ver in reversed(versions[:-1]):
        use_version(name, ver, ctx)
        ctx["use_sketch"] = ver.get("sc_sketch")
        idx = match_profiles(profs, ctx) or (
            match_profiles(kept, ctx) if kept and len(kept) < len(profs) else None
        )
        if idx:
            ctx["sketch_override"] = (name, versions[-1])
            return idx
    use_version(name, versions[-1], ctx)
    ctx["use_sketch"] = versions[-1].get("sc_sketch")
    return None


def match_profiles(profs, ctx):
    """Indices of the SolidCraft profiles that are the same regions as these Fusion profiles.

    A centroid is not a pick: for an L, a ring or a crescent it lies outside its own region, and
    two nested regions can share one. Area plus centroid identifies the region itself, so the
    feature can name it by index (SolidCraft then stores it by its curves). Returns None unless
    every profile finds its own region: the engine does not take indices and points mixed.
    """
    used, out, left = set(), [], []
    for prof in profs:
        found = target_profiles(prof.get("sketch"), ctx)
        area, c = prof.get("area_mm2"), profile_point(prof, ctx)
        if not found or not area or not c:
            return None
        best, best_d = None, None
        for f in found:
            fa, fc = f.get("area_mm2"), f.get("centroid_sketch")
            if fa is None or not fc or (prof.get("sketch"), f.get("index")) in used:
                continue
            # 1 % of the area, and 1e-4 mm2 / 1e-3 mm absolute for slivers: a region of 0.0002 mm2
            # that Fusion makes into a body of its own reads 2 % apart in the two kernels.
            if abs(fa - area) > 0.01 * max(area, fa) + 1e-4:
                continue
            d = math.hypot(fc[0] - c[0], fc[1] - c[1])
            if d <= 0.02 * math.sqrt(max(area, fa)) + 1e-3 and (best_d is None or d < best_d):
                best, best_d = f.get("index"), d
        if best is None:
            left.append((prof, area, c, found))
            continue
        used.add((prof.get("sketch"), best))
        out.append(best)
    if left:
        merged = _merged_regions(left, used)
        if merged is None:
            return None
        out.extend(merged)
    return out


def _merged_regions(left, used):
    """SolidCraft regions that are each the union of two or three of the Fusion profiles left
    over, all of them chosen in the feature, or None unless every left-over profile is covered.

    21 Dec (BandschleifKantenSchleifHalterElu Extrusion1): Fusion splits a region where a spline
    crosses a line (702.0 and 27.4 mm2); SolidCraft finds no crossing there and keeps one region
    of 729.4 mm2. Extruding both Fusion profiles is extruding that one region.
    """
    from itertools import combinations

    if len(left) > 12:
        return None
    rest, out = list(range(len(left))), []
    while rest:
        hit = None
        for k in (2, 3):
            for combo in combinations(rest, k):
                sk = {left[i][0].get("sketch") for i in combo}
                if len(sk) != 1:
                    continue
                a = sum(left[i][1] for i in combo)
                cx = sum(left[i][1] * left[i][2][0] for i in combo) / a
                cy = sum(left[i][1] * left[i][2][1] for i in combo) / a
                for f in left[combo[0]][3]:
                    fa, fc = f.get("area_mm2"), f.get("centroid_sketch")
                    key = (next(iter(sk)), f.get("index"))
                    if fa is None or not fc or key in used:
                        continue
                    if (
                        abs(fa - a) <= 0.01 * max(a, fa) + 1e-4
                        and math.hypot(fc[0] - cx, fc[1] - cy) <= 0.02 * math.sqrt(max(a, fa)) + 1e-3
                    ):
                        hit = (combo, key)
                        break
                if hit:
                    break
            if hit:
                break
        if not hit:
            return None
        used.add(hit[1])
        out.append(hit[1][1])
        rest = [i for i in rest if i not in hit[0]]
    return out


def exact_spline(c, frame_2d=True):
    """(degree, 2D control points) when Fusion's NURBS is one SolidCraft draws exactly: degree 3 or
    5, clamped uniform knots, every weight 1, open, within the sketch plane. Else None."""
    n = c.get("nurbs") or {}
    deg, cps, knots = n.get("degree"), n.get("control_points") or [], n.get("knots") or []
    if deg not in (3, 5) or n.get("periodic") or c.get("closed") or len(cps) < deg + 1:
        return None
    ws = n.get("weights")
    if isinstance(ws, list) and any(abs(w - 1.0) > 1e-9 for w in ws):
        return None
    if len(knots) != len(cps) + deg + 1:
        return None
    lo, hi = knots[0], knots[-1]
    if hi - lo <= 0:
        return None
    k = [(x - lo) / (hi - lo) for x in knots]
    if any(abs(k[i]) > 1e-9 or abs(k[-1 - i] - 1.0) > 1e-9 for i in range(deg + 1)):
        return None
    inner, spans = k[deg + 1 : len(k) - deg - 1], len(cps) - deg
    if any(abs(inner[i] - (i + 1) / spans) > 1e-6 for i in range(len(inner))):
        return None
    pts = []
    for q in cps:
        if len(q) > 2 and abs(q[2]) > 1e-6:
            return None  # off the sketch plane
        pts.append([q[0], q[1]])
    return deg, pts


SLIVER_MM2 = 1e-3  # a profile smaller than this is a drawing artefact, not a region


def profiles_param(step, ctx):
    """Re-find each profile by a point inside it, which survives parameter changes.

    If the profile's own sketch was not translated, the feature cannot be built either: emitting
    it anyway produces a script that fails halfway, which is worse than one that stops short and
    says why.
    """
    profs = step.get("profiles")
    # Crosslink 2026-11-15: a text (or anything else the extractor could not read) used as a
    # profile used to fall through to "all", which extruded the sketch's other regions instead:
    # the family sign came out as a second plate, 78 % too much volume.
    if profs and all(p.get("kind") == "text" for p in profs):
        if len(profs) != 1:
            raise Skip("several sketch texts in one feature")
        # 16 Dec: SolidCraft text first (editable words), the outline when that is refused
        # or did not come out as Fusion's (the pipeline retries with text_outline_only)
        done = False
        if not ctx.get("text_outline_only"):
            n0 = len(ctx["out"])
            try:
                text_native(profs[0], step, ctx, ctx["out"])
                done = True
            except Skip:
                del ctx["out"][n0:]
        if not done:
            text_outline(profs[0], step, ctx, ctx["out"])
        # No profile list at all: the engine then takes every outline and treats a loop inside
        # another as its hole, which is what keeps the insides of a, e and o open. Naming
        # "all" fills them (the family sign came out 2.6 % too heavy).
        return None
    if step.get("profiles_unmapped"):
        raise Skip("a profile of this feature could not be read in Fusion")
    if not profs:
        return "all"
    wanted = {p.get("sketch") for p in profs if p.get("sketch")}
    missing = {w for w in wanted if w and w not in ctx["sketches"]}
    if missing:
        raise Skip("needs sketch {}, which was not translated".format(", ".join(sorted(missing))))
    # A sliver between two curves that almost meet (VentilMotor: 0.0002 mm2 where a spline ends)
    # is a region to Fusion, which may make a body of it. SolidCraft finds it when the curves are
    # the same (exact splines), and then it is named like any other. When it cannot be found
    # again, it is left out rather than failing the feature; the step check judges the result.
    kept = [
        p for p in profs if not (isinstance(p.get("area_mm2"), (int, float)) and p["area_mm2"] < SLIVER_MM2)
    ]
    if len(wanted) == 1:
        ctx["use_sketch"] = (ctx.get("sc_sketch") or {}).get(next(iter(wanted)))
        idx = match_profiles(profs, ctx)
        if idx:
            return idx
        if kept and len(kept) < len(profs):
            idx = match_profiles(kept, ctx)
            if idx:
                return idx
        idx = _match_in_older_namesake(next(iter(wanted)), profs, kept, ctx)
        if idx:
            return idx
    if kept and len(kept) < len(profs):
        profs = kept
    pts = [{"point": q} for q in (profile_point(p, ctx) for p in profs) if q]
    return pts or "all"


def _find_text(prof, ctx):
    """The sketch text a text profile stands for, or None."""
    sk = (ctx.get("sketch_recs") or {}).get(prof.get("sketch")) or {}
    texts = sk.get("texts") or []
    text = next((t for t in texts if t.get("token") == prof.get("text_token")), None)
    if text is None:
        # 16 Dec (VisionPlates, ConnectableSetupBlocks): the profile's token for the text is
        # not the one the sketch recorded (Fusion's tokens are not stable between reads); the
        # words find it when only one text of the sketch has them
        same = [t for t in texts if prof.get("text") is not None and t.get("text") == prof.get("text")]
        text = same[0] if len(same) == 1 else None
    return text


def _glyph_box(text):
    """Where Fusion's letters lie in the sketch: [[x0, y0], [x1, y1]], from the outline if
    there is one (sketch coordinates, as text_outline draws it), else the recorded box."""
    pts = []
    for c in text.get("outline") or []:
        for k in ("start", "end"):
            if c.get(k):
                pts.append(c[k][:2])
        if c.get("center") and c.get("radius_mm"):
            r = c["radius_mm"]
            pts += [[c["center"][0] - r, c["center"][1] - r], [c["center"][0] + r, c["center"][1] + r]]
        pts += [q[:2] for q in c.get("samples") or []]
    if not pts and text.get("bbox_mm"):
        b = text["bbox_mm"]
        pts = [b[0][:2], b[1][:2]]
    if not pts:
        return None
    return [
        [min(p[0] for p in pts), min(p[1] for p in pts)],
        [max(p[0] for p in pts), max(p[1] for p in pts)],
    ]


def _text_params(text):
    """sketch.text's words, font, height and style for a Fusion text, without its place."""
    style = text.get("style") or 0
    params = {"text": text.get("text"), "height": text.get("height_mm"), "font": text.get("font")}
    if style & 1:
        params["bold"] = True
    if style & 2:
        params["italic"] = True
    return params


def _probe_text_box(params, ctx):
    """The box of SolidCraft's letters for this text placed at [0, 0] (left, baseline), or None.

    16 Dec: built once in the CLI. Fusion places a text by its frame, SolidCraft by capital
    height and baseline; digits are lower than capitals, so placing by a computed point left
    them 0.18 mm off. Measuring the letters once and moving them onto Fusion's box is exact."""
    cache = ctx.setdefault("text_probe", {})
    key = json.dumps(params, sort_keys=True)
    if key in cache:
        return cache[key]
    cache[key] = None
    cli = ctx.get("cli")
    if not cli:
        return None
    import tempfile

    cmds = [
        {"command": "sketch.create", "params": {"plane": "XY", "name": "T"}},
        {
            "command": "sketch.text",
            "params": dict(params, at=[0, 0], align="left", vertical_align="baseline"),
        },
        {"command": "sketch.finish", "params": {}},
        {"command": "solid.extrude", "params": {"sketch": "T", "distance": 1, "operation": "new"}},
    ]
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"commands": cmds}, fh)
        p = subprocess.run(
            [cli, "eval", tmp],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            cwd=os.path.dirname(cli) or None,
        )
        boxes = [b.get("bbox") for b in json.loads(p.stdout).get("bodies") or [] if b.get("bbox")]
        if boxes:
            cache[key] = [
                [min(b["min"][0] for b in boxes), min(b["min"][1] for b in boxes)],
                [max(b["max"][0] for b in boxes), max(b["max"][1] for b in boxes)],
            ]
    except Exception:
        cache[key] = None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return cache[key]


def text_native(prof, step, ctx, out):
    """A sketch text as SolidCraft text (sketch.text): the words stay editable and the height
    follows its parameter, as in Fusion. 16 Dec, Jakob: preferred over the outline; the outline
    stays as the way back (text_outline) when the letters do not come out as Fusion's.

    Placed so that SolidCraft's letters cover the box Fusion's letters cover (_probe_text_box),
    at the same size: a text whose letters differ in size from Fusion's is refused here."""
    text = _find_text(prof, ctx)
    spec = (ctx.get("plane_specs") or {}).get(prof.get("sketch"))
    if not text or not spec or not text.get("text") or not text.get("font") or not text.get("height_mm"):
        raise Skip("sketch text: words, font or height not recorded")
    if text.get("h_flip") or text.get("v_flip"):
        raise Skip("sketch text is mirrored")
    want = _glyph_box(text)
    params = _text_params(text)
    have = _probe_text_box(params, ctx)
    if not want or not have:
        raise Skip("sketch text: SolidCraft could not set it (font not installed?)")
    for k in (0, 1):
        a, b = want[1][k] - want[0][k], have[1][k] - have[0][k]
        if abs(a - b) > max(0.02 * a, 0.05):
            raise Skip(f"sketch text comes out {b:.2f} mm instead of {a:.2f} mm")
    at = [round(want[0][k] - have[0][k], 6) for k in (0, 1)]
    if text.get("height_expression"):
        params["height"] = text["height_expression"]
    name = sketch_name("{} text".format(prof.get("sketch") or "Sketch"), ctx)
    out.append({"command": "sketch.create", "params": {"plane": spec, "name": name}})
    out.append(
        {"command": "sketch.text", "params": dict(params, at=at, align="left", vertical_align="baseline")}
    )
    ctx["use_sketch"] = name
    ctx["text_native"] = True


def text_outline(prof, step, ctx, out):
    """Draw a sketch text as the outline curves Fusion made of it, in a sketch of its own.

    The words and the font are in the timeline too, but an outline is the same shape on any
    machine with any fonts. The text is then geometry, not editable text.
    """
    text = _find_text(prof, ctx)
    spec = (ctx.get("plane_specs") or {}).get(prof.get("sketch"))
    if not text or not spec or not text.get("outline"):
        raise Skip("sketch text has no recorded outline")
    if text.get("outline_count", 0) > len(text["outline"]):
        raise Skip("sketch text outline is larger than what was recorded")
    name = sketch_name("{} text".format(prof.get("sketch") or "Sketch"), ctx)
    out.append({"command": "sketch.create", "params": {"plane": spec, "name": name}})
    ctx["use_sketch"] = name
    for c in text["outline"]:
        t = c.get("type")
        if t == "Line3D":
            if math.hypot(c["start"][0] - c["end"][0], c["start"][1] - c["end"][1]) < 1e-7:
                continue
            out.append({"command": "sketch.line", "params": {"points": [c["start"][:2], c["end"][:2]]}})
        elif t == "Arc3D":
            a, b = (
                (c["start"], c["end"]) if (c.get("normal") or [0, 0, 1])[2] >= 0 else (c["end"], c["start"])
            )
            out.append(
                {
                    "command": "sketch.arc.center_point",
                    "params": {"center": c["center"][:2], "start": a[:2], "end": b[:2]},
                }
            )
        elif t == "Circle3D":
            out.append(
                {
                    "command": "sketch.circle.center",
                    "params": {"center": c["center"][:2], "radius": c["radius_mm"]},
                }
            )
        elif c.get("samples"):
            pts = [q[:2] for q in c["samples"]]
            if len(pts) > TEXT_SPLINE_POINTS:
                stp = (len(pts) - 1) / (TEXT_SPLINE_POINTS - 1.0)
                pts = [pts[int(round(k * stp))] for k in range(TEXT_SPLINE_POINTS)]
            out.append({"command": "sketch.spline.fit_point", "params": {"points": pts}})
        else:
            raise Skip(f"sketch text outline holds a {t} that is not drawn yet")

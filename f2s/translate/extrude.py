# SPDX-License-Identifier: Apache-2.0
"""Extrude."""

import math

from f2s.errors import Skip
from f2s.geometry.vec import _cross, _dot
from f2s.model.values import _is_zero, _x, expr, op_of
from f2s.translate.sketch import profiles_param


def emit_extrude(step, out, ctx):
    """One extrude per kind of profile: Fusion takes regions and texts in one feature, here
    each text is drawn as its own outline sketch and extruded with the same settings."""
    profs = step.get("profiles") or []
    texts = [p for p in profs if p.get("kind") == "text"]
    rest = [p for p in profs if p.get("kind") != "text"]
    if not texts or (len(texts) == 1 and not rest):
        return _emit_extrude_one(step, out, ctx)
    detail = {}
    if rest:
        detail = _emit_extrude_one(dict(step, profiles=rest), out, ctx) or {}
    for t in texts:
        one = dict(step, profiles=[t])
        if rest and str(step.get("operation")) in ("3", "4"):
            one["operation"] = "3"
        _emit_extrude_one(one, out, ctx)
    return dict(detail, texts=len(texts))


def _emit_extrude_one(step, out, ctx):
    d = expr(step.get("distance"))
    to = step.get("to_point")
    if not d and not to:
        raise Skip(
            "no distance expression and no target ({})".format(
                step.get("extent_definition") or "unknown extent"
            )
        )

    if d:
        params = {"distance": d}
    else:
        # "To object": the extrude runs until it meets something. Saying where that something is
        # keeps the intent -- it still lands on the face rather than near where the face was.
        params = {"to": to}
        off = expr(step.get("to_offset"))
        if off and not str(off).startswith("0"):
            params["to_offset"] = off
    ctx.pop("use_sketch", None)
    faces = step.get("profile_faces") or []
    if not step.get("profiles") and faces:
        # Crosslink 2026-11-15 (evening): the profile is a face of a body (Press Pull).
        if step.get("profile_count") and len(faces) != step["profile_count"]:
            raise Skip("only {} of {} profile faces were recorded".format(len(faces), step["profile_count"]))
        params.update({"faces": [f["point"] for f in faces], "operation": op_of(step)})
        owners = {f.get("body") for f in faces if f.get("body")}
        if len(owners) == 1:
            got = (ctx.get("names") or {}).get(owners.pop())
            if got:
                params["face_body"] = got
    elif not step.get("profiles"):
        # Without a recorded profile the extrude would take whatever sketch came last: in run 6
        # none of the 171 such extrudes came out right. It is a face of the body that Fusion
        # could not report after the extrude had used it (schema 22 reads it rolled back).
        raise Skip("extrude starts from a face of the body, which was not recorded")
    else:
        params.update({"profiles": profiles_param(step, ctx), "operation": op_of(step)})
    if ctx.get("use_sketch"):
        params["sketch"] = ctx.pop("use_sketch")
    if "profiles" in params and params.get("profiles") is None:
        del params["profiles"]
    so = _start_offset(step, ctx, "profiles" in params)
    if so:
        params["start_offset"] = so
    t = expr(step.get("taper"))
    if t and not str(t).startswith("0"):
        params["taper"] = t
    if str(step.get("extent_type")) == "2" or step.get("is_symmetric") in (True, "True"):
        params["direction"] = "symmetric"
    d2 = expr(step.get("distance_two"))
    if d2:
        params["distance2"] = d2
    out.append({"command": "solid.extrude", "params": params})
    return {}


def _start_offset(step, ctx, from_sketch):
    """Where the extrude starts, as SolidCraft's start_offset along the sketch normal, or None.

    Fusion can start an extrude away from the profile's plane: at an offset, or at a face
    ("From object"). Leaving that out builds the solid in the wrong place, and a join that
    then lands inside the body adds nothing at all. SolidCraft's start_offset is measured
    along the sketch normal (x_dir x y_dir of the plane it was given), so a face parallel to
    the sketch becomes its signed distance from the plane plus Fusion's own offset.
    """
    kind = step.get("start_definition")
    if not kind or kind == "ProfilePlaneStartDefinition":
        return None
    off = expr(step.get("start_offset"))
    if not _is_zero(off):
        # Which way Fusion counts its own start offset has not been checked against a real
        # design yet; a guessed sign would put the solid on the wrong side.
        raise Skip(f"extrude start {kind} with offset {off} not translated")
    if kind == "OffsetStartDefinition":
        return None
    if kind != "FromEntityStartDefinition":
        raise Skip(f"extrude start {kind} not translated")
    if not from_sketch:
        raise Skip("extrude from a body face that starts at an object")
    sketches = {p.get("sketch") for p in step.get("profiles") or [] if p.get("sketch")}
    frame = (ctx.get("frames") or {}).get(next(iter(sketches))) if len(sketches) == 1 else None
    ent = ((_x(step).get("props") or {}).get("startExtent") or {}).get("entity") or {}
    surf = (ent.get("face") or {}).get("surface") or {}
    if not frame or surf.get("type") != "Plane" or not surf.get("origin") or not surf.get("normal"):
        raise Skip("extrude starts at an object that is not a recorded plane")
    n = _cross(frame["x_dir"], frame["y_dir"])
    ln = math.sqrt(_dot(n, n))
    fn = surf["normal"]
    lf = math.sqrt(_dot(fn, fn))
    if not ln or not lf or abs(abs(_dot(n, fn)) / (ln * lf) - 1.0) > 1e-6:
        raise Skip("extrude starts at a face that is not parallel to its sketch")
    d = _dot([a - b for a, b in zip(surf["origin"], frame["origin"])], n) / ln
    d = round(d, 6)
    return None if abs(d) < 1e-9 else f"{d} mm"

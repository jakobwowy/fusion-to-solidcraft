# SPDX-License-Identifier: Apache-2.0
"""Sweep."""

from f2s.errors import Skip
from f2s.model.values import _is_zero, expr, inp, op_of, prop
from f2s.translate.sketch import profiles_param


def _zero_angle(e):
    return e is None or _is_zero(str(e).replace("deg", "").replace("rad", ""))


def _path(step, ctx):
    """SolidCraft's path keys for Fusion's sweep path, from the path read before the step.

    Sketch curves are named by their Fusion tokens, which the sketch translation mapped to the
    engine's curve ids; body edges by a point on each edge, with the rebuild's name of their
    body. A path that mixes the two, or has entities neither way, is not translated.
    """
    path = inp(step, "path") or {}
    items = path.get("items") or []
    if not items or path.get("count", len(items)) != len(items):
        raise Skip("sweep path was not recorded")
    ents = [(it or {}).get("entity") or {} for it in items]
    if all(e.get("_") == "sketch_entity" for e in ents):
        sketches = {e.get("sketch") for e in ents}
        if len(sketches) != 1:
            raise Skip("sweep path runs through several sketches")
        name = sketches.pop()
        ids = (ctx.get("curve_ids") or {}).get(name) or {}
        curves = [ids.get(e.get("token")) for e in ents]
        if not all(curves):
            # Tokens read with the timeline rolled back can differ from the sketch's own. A
            # sketch whose drawn curves are exactly as many as the path has is the path.
            drawn = (ctx.get("drawn_curves") or {}).get(name) or []
            if len(drawn) == len(ents):
                curves = list(drawn)
        if not all(curves):
            raise Skip(f"a curve of the sweep path in sketch {name} was not translated")
        return {"path_sketch": (ctx.get("sc_sketch") or {}).get(name), "path": curves}
    if all(e.get("_") == "edge" for e in ents):
        edges = [e.get("edge") or {} for e in ents]
        bodies = {d.get("body") for d in edges}
        pts = [d.get("point") for d in edges]
        if len(bodies) != 1 or not all(pts):
            raise Skip("sweep path along edges of several bodies or without points")
        body = (ctx.get("names") or {}).get(bodies.pop())
        if not body:
            raise Skip("the body of the sweep path has no counterpart in the rebuild")
        return {"path_body": body, "path_edges": pts}
    raise Skip("sweep path of sketch curves and edges mixed, or of other entities")


def emit_sweep(step, out, ctx):
    """A sweep of sketch profiles along a path of sketch curves or body edges.

    Fusion's orientation 0 keeps the profile parallel, 1 turns it with the path; the twist goes
    along. Taper, profile scaling and guide rails or surfaces are not translated yet.
    """
    if not _zero_angle(expr(prop(step, "taperAngle"))):
        raise Skip("sweep with a taper angle not translated yet")
    if (prop(step, "profileScaling") or 0) != 0:
        raise Skip("sweep with profile scaling not translated yet")
    if inp(step, "guideRail") or prop(step, "guideRail"):
        raise Skip("sweep with a guide rail not translated yet")
    keys = _path(step, ctx)
    ctx.pop("use_sketch", None)
    params = {"profiles": profiles_param(step, ctx), "operation": op_of(step)}
    if not ctx.get("use_sketch"):
        raise Skip("sweep profiles from several sketches or none")
    params["sketch"] = ctx.pop("use_sketch")
    if params["profiles"] in (None, "all"):
        del params["profiles"]
    params.update(keys)
    orient = prop(step, "orientation")
    if orient == 0:
        params["orientation"] = "parallel"
    tw = expr(prop(step, "twistAngle"))
    if not _zero_angle(tw):
        params["twist"] = tw
    if params["operation"] in ("join", "cut", "intersect"):
        # 21 Dec (ToolsStorage Sweeping1): a cut along the plate's rim also cut the two nozzle
        # bodies over its corner; Fusion cuts only the bodies chosen in the feature
        from f2s.translate.extrude import _targets

        tg = _targets(step, ctx, twins="one")
        if tg:
            params["targets"] = tg
    out.append({"command": "solid.sweep", "params": params})
    return {"path": "sketch" if "path_sketch" in keys else "edges"}


def emit_pipe(step, out, ctx):
    """A pipe: a circle of the section size swept along a path, hollow with the section thickness.

    20 Dec (Curved_pipe_internal_weld Pipe1, Pipe2): the path is recorded as a sweep's is.
    Fusion's section size is the circle's diameter. Only a circular section over the whole
    path is translated; square and triangular sections and a partial length are not.
    """
    if prop(step, "sectionType") not in (0, None):
        raise Skip("pipe with a square or triangular section not translated yet")
    dist = prop(step, "distanceOne")
    if isinstance(dist, dict) and abs((dist.get("value") or 1.0) - 1.0) > 1e-9:
        raise Skip("pipe over part of its path not translated yet")
    size = expr(prop(step, "sectionSize"))
    if not size:
        raise Skip("pipe without a section size")
    keys = _path(step, ctx)
    params = {"diameter": size, "operation": op_of(step)}
    if prop(step, "isHollow"):
        wall = expr(prop(step, "sectionThickness"))
        if not wall:
            raise Skip("hollow pipe without a section thickness")
        params["wall"] = wall
    params.update(keys)
    out.append({"command": "solid.pipe", "params": params})
    return {"path": "sketch" if "path_sketch" in keys else "edges"}

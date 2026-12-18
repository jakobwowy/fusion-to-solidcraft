# SPDX-License-Identifier: Apache-2.0
"""Revolve."""

from f2s.errors import Skip
from f2s.geometry.frames import axis_lies_in, to_world, world_axis
from f2s.model.values import expr, op_of, prop
from f2s.translate.sketch import profiles_param


def _axis_of_faces(step, ctx):
    """{origin, dir} of the one axis all revolved faces of the step share, in the design's
    coordinates, or None (no such faces, or more than one axis)."""
    from f2s.translate.sketch import placement_rows

    rows = placement_rows(step.get("parent_component"), ctx)
    if rows is None:
        return None
    axes = []
    for f in (step.get("x") or {}).get("faces") or []:
        sf = f.get("surface") or {}
        if sf.get("type") in ("Cylinder", "Cone", "Torus") and sf.get("origin") and sf.get("axis"):
            axes.append((sf["origin"], sf["axis"]))
    if len(axes) < 2:
        return None
    o0, d0 = axes[0]
    ln = sum(c * c for c in d0) ** 0.5
    d0 = [c / ln for c in d0]
    for o, d in axes[1:]:
        ld = sum(c * c for c in d) ** 0.5
        if abs(abs(sum(d[i] * d0[i] for i in range(3)) / ld) - 1) > 1e-6:
            return None
        w = [o[i] - o0[i] for i in range(3)]
        t = sum(w[i] * d0[i] for i in range(3))
        if max(abs(w[i] - t * d0[i]) for i in range(3)) > 1e-4:
            return None
    origin = [sum(rows[i][k] * o0[k] for k in range(3)) + rows[i][3] for i in range(3)]
    direc = [sum(rows[i][k] * d0[k] for k in range(3)) for i in range(3)]
    return {"origin": origin, "dir": direc}


def _same_line(a, b):
    """Whether two axes {origin, dir} are the same line."""
    da, db = a["dir"], b["dir"]
    la, lb = sum(c * c for c in da) ** 0.5, sum(c * c for c in db) ** 0.5
    if abs(abs(sum(da[i] * db[i] for i in range(3)) / (la * lb)) - 1) > 1e-6:
        return False
    w = [b["origin"][i] - a["origin"][i] for i in range(3)]
    u = [c / la for c in da]
    t = sum(w[i] * u[i] for i in range(3))
    return max(abs(w[i] - t * u[i]) for i in range(3)) < 1e-4


def emit_revolve(step, out, ctx):
    axis = step.get("axis")
    # Crosslink 2026-11-15 (evening): an axis that is a sketch line is recorded in that
    # sketch's own coordinates. Example: a line along the sketch's y on the XZ plane is the
    # world Z axis, and was read as "Y". Bring it into the world through the sketch's frame.
    ax_sketch = prop(step, "axis", "sketch")
    frame = (ctx.get("frames") or {}).get(ax_sketch) if ax_sketch else None
    if axis and axis.get("kind") == "SketchLine" and frame and axis.get("start") and axis.get("end"):
        axis = dict(axis, start=to_world(frame, axis["start"]), end=to_world(frame, axis["end"]))
    # 18 Dec (CNC MinenHalter, Drehen1 in Deckel): the recorded axis line, (1.575, 0) to
    # (1.575, -17.5), is in none of the sketches the revolve could use as the axis Fusion turned
    # about; every cylinder and cone it made shares the world Z axis. Where the faces agree on
    # one axis and the recorded one is another line, the faces' axis is taken.
    faces_axis = _axis_of_faces(step, ctx)
    if faces_axis and axis and axis.get("start") and axis.get("end"):
        d = [axis["end"][k] - axis["start"][k] for k in range(3)]
        if any(abs(c) > 1e-9 for c in d) and not _same_line({"origin": axis["start"], "dir": d}, faces_axis):
            o, dd = faces_axis["origin"], faces_axis["dir"]
            if sum(dd[k] * d[k] for k in range(3)) < 0:
                dd = [-c for c in dd]  # keep the recorded sense: it sets which way a part turn goes
            axis = dict(axis, start=[round(v, 9) for v in o], end=[round(o[k] + dd[k], 9) for k in range(3)])
            ctx["revolve_axis_from_faces"] = True
    name = world_axis(axis)
    if not name:
        if not axis or not axis.get("start") or not axis.get("end"):
            raise Skip("axis is not a world axis through the origin (no axis captured)")
        d = [axis["end"][k] - axis["start"][k] for k in range(3)]
        ln = sum(c * c for c in d) ** 0.5
        if ln < 1e-9:
            raise Skip("revolve axis has no length")
        name = {"origin": [round(v, 9) for v in axis["start"]], "dir": [round(c / ln, 12) for c in d]}
    else:
        for prof in step.get("profiles") or []:
            pframe = (ctx.get("frames") or {}).get(prof.get("sketch"))
            if not axis_lies_in(pframe, name):
                raise Skip("the {} axis does not lie in sketch {}'s plane".format(name, prof.get("sketch")))
    ctx.pop("use_sketch", None)
    params = {
        "axis": name,
        # The extractor never fills the flat `angle`; Fusion's extent holds it. A half
        # revolve taken as the default 360 deg came out with twice the volume.
        "angle": expr(step.get("angle")) or expr(prop(step, "extentDefinition", "angle"), "360 deg"),
        "profiles": profiles_param(step, ctx),
        "operation": op_of(step),
    }
    if ctx.get("use_sketch"):
        params["sketch"] = ctx.pop("use_sketch")
    a2 = expr(step.get("angle2"))
    if a2:
        params["angle2"] = a2
    sym = step.get("is_symmetric") in (True, "True") or prop(step, "extentDefinition", "isSymmetric") is True
    if str(step.get("extent_type")) == "2" or sym:
        params["direction"] = "symmetric"
    out.append({"command": "solid.revolve", "params": params})
    res = {"axis": name}
    if ctx.pop("revolve_axis_from_faces", None):
        res["axis_from"] = "Fusion's revolved faces"
    return res

# SPDX-License-Identifier: Apache-2.0
"""Revolve."""

from f2s.errors import Skip
from f2s.geometry.frames import axis_lies_in, world_axis
from f2s.model.values import expr, op_of
from f2s.translate.sketch import profiles_param


def emit_revolve(step, out, ctx):
    axis = step.get("axis")
    # Crosslink 2026-11-15 (evening): an axis that is a sketch line is recorded in that
    # sketch's own coordinates. Example: a line along the sketch's y on the XZ plane is the
    # world Z axis, and was read as "Y". Bring it into the world through the sketch's frame.
    ax_sketch = (((step.get("x") or {}).get("props") or {}).get("axis") or {}).get("sketch")
    frame = (ctx.get("frames") or {}).get(ax_sketch) if ax_sketch else None
    if axis and axis.get("kind") == "SketchLine" and frame and axis.get("start") and axis.get("end"):

        def world(q):
            return [
                frame["origin"][k] + q[0] * frame["x_dir"][k] + q[1] * frame["y_dir"][k] for k in range(3)
            ]

        axis = dict(axis, start=world(axis["start"]), end=world(axis["end"]))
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
        "angle": expr(step.get("angle"), "360 deg"),
        "profiles": profiles_param(step, ctx),
        "operation": op_of(step),
    }
    if ctx.get("use_sketch"):
        params["sketch"] = ctx.pop("use_sketch")
    a2 = expr(step.get("angle2"))
    if a2:
        params["angle2"] = a2
    if str(step.get("extent_type")) == "2" or step.get("is_symmetric") in (True, "True"):
        params["direction"] = "symmetric"
    out.append({"command": "solid.revolve", "params": params})
    return {"axis": name}

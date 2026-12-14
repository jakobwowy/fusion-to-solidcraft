# SPDX-License-Identifier: Apache-2.0
"""Revolve."""

from f2s.errors import Skip
from f2s.geometry.frames import axis_lies_in, to_world, world_axis
from f2s.model.values import expr, op_of, prop
from f2s.translate.sketch import profiles_param


def emit_revolve(step, out, ctx):
    axis = step.get("axis")
    # Crosslink 2026-11-15 (evening): an axis that is a sketch line is recorded in that
    # sketch's own coordinates. Example: a line along the sketch's y on the XZ plane is the
    # world Z axis, and was read as "Y". Bring it into the world through the sketch's frame.
    ax_sketch = prop(step, "axis", "sketch")
    frame = (ctx.get("frames") or {}).get(ax_sketch) if ax_sketch else None
    if axis and axis.get("kind") == "SketchLine" and frame and axis.get("start") and axis.get("end"):
        axis = dict(axis, start=to_world(frame, axis["start"]), end=to_world(frame, axis["end"]))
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
    return {"axis": name}

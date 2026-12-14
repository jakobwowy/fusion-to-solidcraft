# SPDX-License-Identifier: Apache-2.0
"""Split face."""

from f2s.errors import Skip
from f2s.model.values import inp, prop


def emit_split_face(step, out, ctx):
    """Split faces along the curves of one sketch (solid.split_face with `sketch`).

    SolidCraft splits with every curve of the sketch. When the sketch holds more curves than the
    tool (Gridfinity: the face's own outline next to the inset loop that splits it), they are
    used too and the step check, which compares face counts, says whether that changed anything
    Fusion did not. Fusion's "extend the splitting tool" off is `loops: true`
    (the closed outline cuts along itself only). The faces are named by the points the
    extractor recorded on them; the volume does not change, the step check compares the bodies.
    """
    tool = inp(step, "splittingTool") or {}
    items = tool.get("items") or []
    if not items or tool.get("count", len(items)) != len(items):
        raise Skip("splitting tool was not recorded")
    if not all((it or {}).get("_") == "sketch_entity" for it in items):
        raise Skip("splitting tool is not made of sketch curves")
    sketches = {it.get("sketch") for it in items}
    if len(sketches) != 1:
        raise Skip("splitting tool runs through several sketches")
    name = sketches.pop()
    sc_name = (ctx.get("sc_sketch") or {}).get(name)
    if name not in (ctx.get("sketches") or ()) or not sc_name:
        raise Skip(f"needs sketch {name}, which was not translated")
    drawn = (ctx.get("drawn_curves") or {}).get(name) or []
    extra = max(0, len(drawn) - len(items))
    pts = [p for p in step.get("face_points") or [] if p]
    if not pts:
        raise Skip("no point on the faces to split")
    params = {"faces": pts, "sketch": sc_name}
    if prop(step, "isSplittingToolExtended") is False:
        params["loops"] = True
    out.append({"command": "solid.split_face", "params": params})
    return {"extra_curves": extra} if extra else {}

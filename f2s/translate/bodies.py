# SPDX-License-Identifier: Apache-2.0
"""Move, combine, remove, scale, mirror, split, copy."""

from f2s.errors import Skip
from f2s.geometry.frames import _plane_of
from f2s.model.values import _unwrap, _x
from f2s.translate.context import _body_names, sc_bodies, sc_body
from f2s.verify.match import _sig, match_bodies


def emit_move(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    names = _body_names(ins.get("inputEntities"))
    if not names:
        raise Skip("move has no recorded bodies")
    m = ((x.get("props") or {}).get("transform") or {}).get("row_major_cm") or step.get("transform")
    if not m or len(m) < 12:
        raise Skip("move has no transform")
    m = [round(v, 12) for v in m[:12]]
    for k in (3, 7, 11):
        m[k] = round(m[k] * 10.0, 9)  # centimetres to millimetres
    out.append(
        {
            "command": "solid.move",
            "params": {
                "bodies": [b for n in names for b in sc_bodies(n, ctx)],
                "matrix": m + [0.0, 0.0, 0.0, 1.0],
            },
        }
    )
    return {"bodies": names}


def emit_combine(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    target = _body_names(ins.get("targetBody"))
    tools = _body_names(ins.get("toolBodies"))
    if len(target) != 1 or not tools:
        raise Skip("combine has no recorded target and tools")
    op = {"0": "join", "1": "cut", "2": "intersect"}.get(str(step.get("operation")))
    if not op:
        raise Skip("combine operation {} unknown".format(step.get("operation")))
    if len(sc_bodies(target[0], ctx)) > 1:
        raise Skip(f"combine target {target[0]} is several separate lumps in the rebuild")
    params = {
        "target": sc_body(target[0], ctx),
        "tools": [b for n in tools for b in sc_bodies(n, ctx)],
        "operation": op,
    }
    if step.get("keep_tools"):
        params["keep_tools"] = True
    if (x.get("props") or {}).get("isNewComponent"):
        raise Skip("combine into a new component")
    out.append({"command": "solid.combine", "params": params})
    return {"target": target[0], "tools": tools, "operation": op}


def emit_remove(step, out, ctx):
    x = _x(step)
    names = []
    try:
        names = _body_names((x.get("inputs") or {}).get("body"))
    except Skip:
        names = []
    if not names:
        # The removed body is the one that was there before the step and is not after it.
        after = step.get("bodies_after")
        before = ctx.get("fusion_bodies")
        if isinstance(after, list) and before:
            left = {b.get("name") for b in after}
            names = [b.get("name") for b in before if b.get("name") not in left]
            if not names and ctx.get("built") is not None:
                # Two bodies of one name (the halves of a split): tell them apart by shape.
                still = [_sig(b) for b in after]
                paired = match_bodies(before, ctx["built"])[0]
                sc = [
                    n for i, b in enumerate(before) if _sig(b) not in still for n in (paired.pairs[i] or [])
                ]
                if sc:
                    out.append({"command": "solid.remove", "params": {"bodies": sc}})
                    return {"bodies": sc, "found_by": "shape"}
    if not names:
        raise Skip("remove has no recorded body")
    out.append(
        {"command": "solid.remove", "params": {"bodies": [b for n in names for b in sc_bodies(n, ctx)]}}
    )
    return {"bodies": names}


def emit_scale(step, out, ctx):
    x = _x(step)
    p, ins = x.get("props") or {}, x.get("inputs") or {}
    names = _body_names(ins.get("inputEntities"))
    if not names:
        raise Skip("scale has no recorded bodies")
    origin = _unwrap(ins.get("point"))
    if not origin:
        raise Skip("scale has no recorded base point")
    params = {"bodies": [b for n in names for b in sc_bodies(n, ctx)], "origin": origin}
    if p.get("scaleFactor"):
        params["factor"] = _unwrap(p["scaleFactor"])
    elif p.get("xScale"):
        params["factors"] = [_unwrap(p.get(k)) for k in ("xScale", "yScale", "zScale")]
    else:
        raise Skip("scale has no recorded factor")
    out.append({"command": "solid.scale", "params": params})
    return {"bodies": names}


def emit_mirror(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    names = _body_names(ins.get("inputEntities"))
    plane = _plane_of(ins.get("mirrorPlane")) or _plane_of((x.get("props") or {}).get("mirrorPlane"))
    if not names or not plane:
        raise Skip("mirror has no recorded bodies or plane")
    params = {"bodies": [b for n in names for b in sc_bodies(n, ctx)], "plane": plane}
    if (x.get("props") or {}).get("isCombine"):
        params["combine"] = True
    out.append({"command": "solid.mirror", "params": params})
    return {"bodies": names}


def emit_split(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    names = _body_names(ins.get("splitBodies"))
    plane = _plane_of(ins.get("splittingTool"))
    if not names:
        raise Skip("split has no recorded body")
    tool = None
    t = ins.get("splittingTool")
    if (
        not plane
        and isinstance(t, dict)
        and t.get("_") == "face"
        and (t["face"].get("point") and t["face"].get("body"))
    ):
        # a curved face: SolidCraft splits along that face's surface, extended
        tool = {"body": sc_body(t["face"]["body"], ctx), "point": t["face"]["point"]}
    if not plane and not tool:
        raise Skip("split tool is not a plane or a face of a body")
    for n in names:
        params = {"body": sc_body(n, ctx)}
        if plane:
            params["plane"] = plane
        else:
            params["tool"] = tool
        out.append({"command": "solid.split_body", "params": params})
    return {"bodies": names, "tool": "plane" if plane else "face"}


def emit_copy_body(step, out, ctx):
    x = _x(step)
    names = _body_names((x.get("inputs") or {}).get("sourceBody") or (x.get("props") or {}).get("sourceBody"))
    if not names:
        raise Skip("copy has no recorded source body")
    out.append(
        {
            "command": "solid.move",
            "params": {
                "bodies": [b for n in names for b in sc_bodies(n, ctx)],
                "copy": True,
                "matrix": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0],
            },
        }
    )
    return {"bodies": names}

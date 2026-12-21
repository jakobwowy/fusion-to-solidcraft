# SPDX-License-Identifier: Apache-2.0
"""Move, combine, remove, scale, mirror, split, copy."""

from f2s.errors import Skip
from f2s.geometry.frames import _plane_of
from f2s.model.values import _unwrap, _x, inp, prop
from f2s.translate.context import _body_names, sc_bodies, sc_body
from f2s.verify.match import _sig, match_bodies

IDENTITY = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def emit_move(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    names = _body_names(ins.get("inputEntities"))
    if not names:
        raise Skip("move has no recorded bodies")
    m = prop(step, "transform", "row_major_cm") or step.get("transform")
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


def _tools_left_alone(step, ins, tools):
    """Tool bodies that are still there after the step, unchanged, under any name.

    20 Dec (CableSliderAbsaugungsSchlauch Kombinieren1): Fusion lists two tools, but the second
    is still a body of its own after the step (Körper2, then Körper5, same volume and box) and a
    later combine takes it. Fusion's tool list is read with the timeline at its end; a body
    left as it was did not take part.
    """
    after = step.get("bodies_after")
    if not isinstance(after, list):
        return []
    items = [
        it.get("body") or {}
        for it in (ins.get("toolBodies") or {}).get("items") or []
        if isinstance(it, dict)
    ]

    def same(a, b):
        va, vb = a.get("volume_mm3"), b.get("volume_mm3")
        if not va or not vb or abs(va - vb) > 1e-6 * max(va, vb):
            return False
        ba, bb = a.get("bbox_mm"), b.get("bbox_mm")
        return bool(ba and bb) and all(abs(ba[i][k] - bb[i][k]) < 1e-6 for i in range(2) for k in range(3))

    return [b.get("name") for b in items if b.get("name") in tools and any(same(b, a) for a in after)]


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
    left = _tools_left_alone(step, ins, tools)
    if left and not step.get("keep_tools") and len(left) < len(tools):
        tools = [t for t in tools if t not in left]
    params = {
        "target": sc_body(target[0], ctx),
        "tools": [b for n in tools for b in sc_bodies(n, ctx)],
        "operation": op,
    }
    if step.get("keep_tools"):
        params["keep_tools"] = True
    if prop(step, "isNewComponent"):
        # 21 Dec (DrillStandModules, four times): Fusion leaves the target as it was and puts the
        # result in a new component. SolidCraft's new_component moves the changed target there,
        # so the target is copied first and the copy is combined.
        comp = step.get("parent_component")
        if not comp:
            raise Skip("combine into a new component without a new component's name")
        # the step index keeps the name unique: DrillStandModules has four "Kombinieren1" on Body1
        copy = "{} ({} {})".format(params["target"], step.get("name") or "copy", step.get("index"))
        out.append(
            {
                "command": "solid.move",
                "params": {"bodies": [params["target"]], "copy": True, "matrix": IDENTITY, "body_name": copy},
            }
        )
        params["target"] = copy
        if comp not in (ctx.get("components") or set()):
            params.update(new_component=True, component_name=comp)
            ctx.setdefault("components", set()).add(comp)
        # else Fusion placed the empty component just before (DrillStandModules step 18): the
        # copy stays in the root and moves there with the other bodies at the end
    out.append({"command": "solid.combine", "params": params})
    return {"target": target[0], "tools": tools, "operation": op}


def emit_remove(step, out, ctx):
    _x(step)  # no feature data: Skip with that reason
    names = []
    try:
        names = _body_names(inp(step, "body"))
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


def _occurrence_items(v):
    """The occurrences of a selection that holds nothing else, or None."""
    items = (v or {}).get("items") if isinstance(v, dict) and v.get("_") == "list" else None
    if not items or (v.get("count") or 0) > len(items):
        return None
    if all(isinstance(it, dict) and it.get("_") == "occurrence" for it in items):
        return items
    return None


def _emit_mirror_component(step, occs, plane, out, ctx):
    """Fusion's mirror of whole components: a mirrored copy of their bodies in a new component.

    15 Dec (AbsaugungKugelVentil MirrorComponent1): Fusion makes "case(Mirror)" holding the mirror
    image of each body of "case". Here the bodies are mirrored without combining and the new
    component is created; finish_structure moves the copies into it by pairing, as for any body.
    """
    comps = {(it.get("full_path") or it.get("name") or "").split("+")[-1].rsplit(":", 1)[0] for it in occs}
    # 18 Dec (VisionPlates, Komponente spiegeln1): the mirrored LangSpacer:1 holds Kontrast:1,
    # and Fusion mirrors its bodies too (into Kontrast(Spiegeln)); 1 body taken for 4 made
    paths = [it.get("full_path") for it in occs if it.get("full_path")]
    for p, (c, _m) in (ctx.get("placements") or {}).items():
        if any(p.startswith(q + "+") for q in paths):
            comps.add(c)
    before = ctx.get("fusion_bodies") or []
    src = [b.get("name") for b in before if b.get("component") in comps and b.get("solid") is not False]
    after = step.get("bodies_after") if isinstance(step.get("bodies_after"), list) else None
    if not src or after is None:
        raise Skip("mirrored component has no recorded bodies")
    had = {(b.get("name"), b.get("component")) for b in before}
    new = [b for b in after if (b.get("name"), b.get("component")) not in had and b.get("solid") is not False]
    if len(new) != len(src):
        # a component with sub-components, or bodies Fusion did not copy: not this simple case
        raise Skip(f"component mirror makes {len(new)} bodies from {len(src)}")
    out.append(
        {
            "command": "solid.mirror",
            "params": {"bodies": [b for n in src for b in sc_bodies(n, ctx)], "plane": plane},
        }
    )
    made = ctx.setdefault("components", set())
    for comp in sorted({b.get("component") for b in new if b.get("component")} - made):
        out.append({"command": "component.create", "params": {"name": comp, "activate": False}})
        made.add(comp)
    return {"bodies": src, "components_mirrored": sorted(comps)}


_LOCAL_NORMALS = {"XY": [0.0, 0.0, 1.0], "XZ": [0.0, 1.0, 0.0], "YZ": [1.0, 0.0, 0.0]}


def _mirrored_box(bb, plane):
    """The box of a box's corners mirrored at a plane."""
    o, n = plane["origin"], plane["normal"]
    ln = sum(v * v for v in n) ** 0.5
    n = [v / ln for v in n]
    pts = []
    for x in (bb[0][0], bb[1][0]):
        for y in (bb[0][1], bb[1][1]):
            for z in (bb[0][2], bb[1][2]):
                p = [x, y, z]
                d = sum((p[i] - o[i]) * n[i] for i in range(3))
                pts.append([p[i] - 2 * d * n[i] for i in range(3)])
    return [[min(q[i] for q in pts) for i in range(3)], [max(q[i] for q in pts) for i in range(3)]]


def _plane_fits(plane, names, step, ctx):
    """Whether mirroring each named body's box at `plane` lands on a box Fusion has after."""
    before = {b.get("name"): b.get("bbox_mm") for b in ctx.get("fusion_bodies") or []}
    after = [b.get("bbox_mm") for b in step.get("bodies_after") or [] if b.get("bbox_mm")]
    if not names or not after:
        return False
    for n in names:
        bb = before.get(n)
        if not bb:
            return False
        q = _mirrored_box(bb, plane)
        if not any(max(abs(u - v) for qa, qb in zip(q, a) for u, v in zip(qa, qb)) < 1e-2 for a in after):
            return False
    return True


def _placed_origin_plane(v, step, ctx):
    """A component's origin plane where the component is placed now, or None.

    17 Dec (ParallelAnschlag, Spiegeln1 in Schraubenfixierung): Fusion recorded the component's
    XY plane at z = 129.6 with normal +Y, while the mirror it made lies at z = 100 with normal
    +Z: the recorded numbers belong to another placement of the component. The plane named XY
    of a placed component is its XY plane carried by the placement."""
    from f2s.translate.sketch import placement_rows

    if not (isinstance(v, dict) and v.get("_") == "construction_plane" and v.get("name") in _LOCAL_NORMALS):
        return None
    rows = placement_rows(step.get("parent_component"), ctx)
    if rows is None:
        return None
    n = _LOCAL_NORMALS[v["name"]]
    return {
        "origin": [rows[i][3] for i in range(3)],
        "normal": [sum(rows[i][k] * n[k] for k in range(3)) for i in range(3)],
    }


def emit_mirror(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    plane = _plane_of(ins.get("mirrorPlane")) or _plane_of(prop(step, "mirrorPlane"))
    raw = ins.get("mirrorPlane") or prop(step, "mirrorPlane")
    placed = _placed_origin_plane(raw, step, ctx)
    ie0 = ins.get("inputEntities")
    only_bodies = isinstance(ie0, dict) and all(
        isinstance(it, dict) and it.get("_") == "body" for it in ie0.get("items") or [{}]
    )
    if placed and plane and only_bodies:
        names0 = _body_names(ie0)
        if not _plane_fits(plane, names0, step, ctx) and _plane_fits(placed, names0, step, ctx):
            plane = placed
    occs = _occurrence_items(ins.get("inputEntities"))
    if occs and plane:
        return _emit_mirror_component(step, occs, plane, out, ctx)
    ie = ins.get("inputEntities")
    items = ie.get("items") if isinstance(ie, dict) else None
    if plane and items and all(isinstance(it, dict) and it.get("_") == "object" for it in items):
        # 18 Dec (VacuumPadRoundWithORing Spiegeln2): Fusion mirrors two cut extrusions, not a
        # body; SolidCraft's mirror takes features as a pattern does
        from f2s.translate.patterns import _pattern_subject

        subject = _pattern_subject(step, ctx)
        out.append({"command": "solid.mirror", "params": dict(subject, plane=plane)})
        return {"features": subject.get("features")}
    names = _body_names(ins.get("inputEntities"))
    if not names or not plane:
        raise Skip("mirror has no recorded bodies or plane")
    params = {"bodies": [b for n in names for b in sc_bodies(n, ctx)], "plane": plane}
    if prop(step, "isCombine"):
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
    if not plane and not tool and isinstance(t, dict) and t.get("_") == "body" and (t.get("body") or {}).get("name"):
        # 21 Dec (KehrAbsaugung Teilen1): a strip split by the shelled housing it runs through
        # SolidCraft splits by a surface body only; the same pieces: what lies outside the tool
        # (a cut keeping the tool) and what lies inside it (an intersection of a copy)
        tb = sc_body(t["body"]["name"], ctx)
        for n in names:
            b = sc_body(n, ctx)
            copy = "{} ({} {})".format(b, step.get("name") or "split", step.get("index"))
            out.append({"command": "solid.move", "params": {"bodies": [b], "copy": True, "matrix": IDENTITY, "body_name": copy}})
            out.append({"command": "solid.combine", "params": {"target": b, "tools": [tb], "operation": "cut", "keep_tools": True}})
            out.append({"command": "solid.combine", "params": {"target": copy, "tools": [tb], "operation": "intersect", "keep_tools": True}})
        return {"bodies": names, "tool": "body"}
    if not plane and not tool:
        raise Skip("split tool is not a plane or a face of a body")
    more = _more_cut_planes(step, ctx, names, plane)
    if more:
        # one body, cut at every plane Fusion's new faces lie on; the piece that is cut next
        # keeps the name, so the next command can still name it
        body = sc_body(names[0], ctx)
        planes = [plane] + [m[0] for m in more]
        for k, pl in enumerate(planes):
            params = {"body": body, "plane": pl}
            if k + 1 < len(planes):
                params["keep_name_at"] = more[k][1]
            out.append({"command": "solid.split_body", "params": params})
        return {"bodies": names, "tool": "planes", "planes": len(planes)}
    for n in names:
        params = {"body": sc_body(n, ctx)}
        if plane:
            params["plane"] = plane
        else:
            params["tool"] = tool
        out.append({"command": "solid.split_body", "params": params})
    return {"bodies": names, "tool": "plane" if plane else "face"}


def _same_plane(a, b):
    import math

    na, nb = a["normal"], b["normal"]
    la, lb = math.sqrt(sum(v * v for v in na)), math.sqrt(sum(v * v for v in nb))
    dot = sum(x * y for x, y in zip(na, nb)) / (la * lb)
    if abs(abs(dot) - 1) > 1e-6:
        return False
    return abs(sum((a["origin"][i] - b["origin"][i]) * na[i] for i in range(3)) / la) < 1e-3


def _more_cut_planes(step, ctx, names, plane):
    """Further planes a split cut at, beyond the one tool Fusion recorded, or None.

    15 Dec (SchubladenschrankHochEinReihig Teilen1): one face of a U-shaped frame split it into
    four boards; the recorded tool is the face at x = 0, but the new faces lie on x = 0 and
    x = 490. When one body became more than two pieces and every new face is planar, each of
    their planes is a cut. -> [(plane, a point on its new face)] in Fusion's order, or None.
    """
    if not plane or len(names) != 1:
        return None
    after, before = step.get("bodies_after"), ctx.get("fusion_bodies") or []
    if not isinstance(after, list):
        return None
    if len([b for b in after if b.get("solid") is not False]) - len(before) < 2:
        return None
    faces = (step.get("x") or {}).get("faces") or []
    out = []
    for f in faces:
        surf = f.get("surface") or {}
        if surf.get("type") != "Plane" or not f.get("point"):
            return None
        pl = {"origin": surf["origin"], "normal": surf["normal"]}
        if _same_plane(pl, plane) or any(_same_plane(pl, o) for o, _ in out):
            continue
        out.append((pl, f["point"]))
    return out or None


def emit_copy_body(step, out, ctx):
    _x(step)  # no feature data: Skip with that reason
    names = _body_names(inp(step, "sourceBody") or prop(step, "sourceBody"))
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


def emit_cut_paste(step, out, ctx):
    """Cut and paste of a body into another component. The body keeps its shape and place;
    only its component changes, and the end of the script puts every body into the component
    Fusion has it in. So no command, as long as Fusion's bodies are the same before and after
    (all ten cases in the MFT-CNC designs)."""
    import collections

    after = step.get("bodies_after")
    if not isinstance(after, list):
        raise Skip("cut and paste without recorded bodies")

    def key(b):
        bb = b.get("bbox_mm") or [[0, 0, 0], [0, 0, 0]]
        return (tuple(round(v, 3) for q in bb for v in q), round(b.get("volume_mm3") or 0.0, 1))

    before = ctx.get("fusion_bodies") or []
    solid = [b for b in after if b.get("solid") is not False]
    if collections.Counter(map(key, solid)) != collections.Counter(map(key, before)):
        raise Skip("cut and paste changes the bodies, not only their component")
    return {"component_change": True}

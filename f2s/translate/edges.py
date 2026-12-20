# SPDX-License-Identifier: Apache-2.0
"""Fillet, chamfer, shell, draft, offset faces."""

from f2s.errors import Skip
from f2s.model.records import edge_sets
from f2s.model.values import expr, inp


def _tangent_param(es):
    """SolidCraft's tangent_chain for an edge set, or None to keep its default (true).

    Off where Fusion had it off, and where Fusion selected whole faces: their edges are listed
    one by one, and following tangent chains from them could reach edges outside those faces.
    """
    if es.from_faces or es.tangent_chain is False:
        return False
    return None


def _grouped(sets, size_of):
    """Edge sets as the commands that build them: [(set, size, points)].

    Fusion builds all sets of one feature in a single operation. Here each command is its own
    operation, so an edge that two sets share (two picked faces meeting at it) is gone after
    the first, and the second meets only the corner its chamfer left ("is where 2 edges meet").
    Such an edge stays with the first set. Sets with the same settings become one command,
    which also keeps their corners in one blend as in Fusion.
    """
    seen, out, by_key = set(), [], {}
    for es in sets:
        size = size_of(es)
        if not size:
            continue
        pts = []
        for q in es.points:
            k = tuple(round(v, 6) for v in q)
            if k not in seen:
                seen.add(k)
                pts.append(q)
        if not pts:
            continue
        key = (size, es.size2, es.angle, _tangent_param(es))
        if key in by_key:
            by_key[key][2].extend(pts)
        else:
            by_key[key] = (es, size, pts)
            out.append(by_key[key])
    return out


def _only_body(step, ctx):
    """The rebuild's name of the one body a feature works on, or None.

    Crosslink 2026-11-15 (evening): where two bodies touch, a point on an edge lies on edges of
    both and SolidCraft asks which body is meant. Fusion recorded the bodies the feature
    touched; when that is exactly one, has one name of its own and one counterpart, name it.
    """
    x = step.get("x") or {}
    bs = x.get("bodies") or []
    if x.get("body_count") != 1 or len(bs) != 1:
        return None
    name = bs[0].get("name")
    fusion = ctx.get("fusion_bodies") or []
    same = [i for i, b in enumerate(fusion) if b.get("name") == name]
    if name in (ctx.get("groups") or {}):
        return None
    if len(same) > 1:
        # 16 Dec: twins of a component placed more than once (MFT-Table's Bohrvorlage); the
        # first one gets the feature, f2s.twins copies the result onto the others
        if {fusion[i].get("component") for i in same} != {bs[0].get("component")}:
            return None
        from f2s.translate.context import rebuilt_of

        try:
            got = rebuilt_of(same[0], fusion, ctx)
        except Skip:
            return None
        return got[0] if len(got) == 1 else None
    if len(same) != 1:
        return None
    return (ctx.get("names") or {}).get(name)


def _per_body(step, ctx, pts):
    """[(rebuilt body, points)] for a feature over several bodies, or None.

    15 Dec (SchubladenModularSchrank Abrundung2): Fusion rounds edges of two touching bodies in
    one feature, and a point where they meet lies on edges of both, which SolidCraft refuses
    without a body. Each point goes to the body whose extent holds it; a point both hold goes
    to both (Fusion's list names it once per body). Only when every body Fusion recorded has
    one name of its own and one counterpart.
    """
    x = step.get("x") or {}
    bs = x.get("bodies") or []
    if (x.get("body_count") or 0) < 2 or len(bs) != x.get("body_count"):
        return None
    fusion, names, groups = ctx.get("fusion_bodies") or [], ctx.get("names") or {}, ctx.get("groups") or {}
    boxes = []
    for b in bs:
        n, bb = b.get("name"), b.get("bbox_mm")
        if not bb or n in groups or not names.get(n) or sum(1 for f in fusion if f.get("name") == n) != 1:
            return None
        boxes.append((names[n], bb))
    if len({sc for sc, _ in boxes}) != len(boxes):
        return None
    # 17 Dec (Kabeldurchführung Fase5: two halves of a split, each box holding most of the
    # other): where several boxes hold a point, the faces the feature made decide. Each lies at
    # its edge and names its body; a point only the faces of one body hold goes to that body.
    made = {}
    for f in x.get("faces") or []:
        if f.get("body") in names and f.get("bbox_mm"):
            made.setdefault(names[f["body"]], []).append(f["bbox_mm"])

    def inside(q, bb):
        return all(bb[0][k] - 1e-3 <= q[k] <= bb[1][k] + 1e-3 for k in range(3))

    out = {sc: [] for sc, _ in boxes}
    for q in pts:
        hit = [sc for sc, bb in boxes if inside(q, bb)]
        if not hit:
            return None
        if len(hit) > 1:
            by_face = [sc for sc in hit if any(inside(q, fb) for fb in made.get(sc, ()))]
            if by_face:
                hit = by_face
        for sc in hit:
            out[sc].append(q)
    return [(sc, p) for sc, p in out.items() if p]


def _emit_edges(command, base, es, pts, step, ctx, out):
    """One command for these edges, or one per body when they lie on several."""
    only = _only_body(step, ctx)
    split = None if only else _per_body(step, ctx, pts)
    for body, p in split or [(only, pts)]:
        params = dict(base, edges=p)
        if body:
            params["body"] = body
        if _tangent_param(es) is not None:
            params["tangent_chain"] = _tangent_param(es)
        out.append({"command": command, "params": params})


def emit_fillet(step, out, ctx):
    sets = edge_sets(step, ("radius",))
    if not sets:
        raise Skip("no edge geometry captured ({} edges referenced)".format(step.get("edge_count", "?")))
    made = 0
    for es, size, pts in _grouped(sets, lambda es: es.size or expr(step.get("radius"))):
        _emit_edges("solid.fillet", {"radius": size}, es, pts, step, ctx, out)
        made += 1
    if not made:
        raise Skip("no radius expression on any edge set")
    return {"edge_sets": made, "edges": sum(len(es.points) for es in sets)}


def emit_chamfer(step, out, ctx):
    sets = edge_sets(step, ("distance", "radius"))
    if not sets:
        raise Skip("no edge geometry captured ({} edges referenced)".format(step.get("edge_count", "?")))
    made = 0
    size_of = lambda es: es.size or expr(step.get("distance")) or expr(step.get("radius"))  # noqa: E731
    for es, size, pts in _grouped(sets, size_of):
        params = {"distance": size}
        # Two distances, or a distance and an angle. Which face counts as the first is not
        # recorded; SolidCraft takes the one facing up most, and the lockstep check says
        # whether that was Fusion's.
        if es.size2:
            params["distance2"] = es.size2
        elif es.angle:
            params["angle"] = es.angle
        _emit_edges("solid.chamfer", params, es, pts, step, ctx, out)
        made += 1
    if not made:
        raise Skip("no chamfer distance on any edge set")
    return {"edge_sets": made, "edges": sum(len(es.points) for es in sets)}


def _opened_faces(step, ctx):
    """Where a shell was opened, worked out from the cavity it left.

    Crosslink 2026-11-15. The faces a shell removes are gone after the step and were not read
    before it, so the recorded points lie on the new inner walls (the engine: "no face at").
    The cavity's box reaches the body's own box exactly on the opened sides; a point in the
    middle of each such side lies on the removed face for the box-like bodies this covers. The
    lockstep check after the step catches the cases where it does not.
    """
    x = step.get("x") or {}
    inner = [f.get("bbox_mm") for f in x.get("faces") or [] if f.get("bbox_mm")]
    bodies = x.get("bodies") or []
    if not inner or len(bodies) != 1 or not bodies[0].get("bbox_mm") or len(inner) != x.get("face_count"):
        return None
    lo = [min(b[0][k] for b in inner) for k in range(3)]
    hi = [max(b[1][k] for b in inner) for k in range(3)]
    blo, bhi = bodies[0]["bbox_mm"]
    mid = [(lo[k] + hi[k]) / 2.0 for k in range(3)]
    pts = []
    for k in range(3):
        for edge, body_edge in ((lo[k], blo[k]), (hi[k], bhi[k])):
            if abs(edge - body_edge) < 1e-6:
                q = list(mid)
                q[k] = body_edge
                pts.append([round(v, 9) for v in q])
    return pts or None


def _input_face_points(step, key):
    """Points on the faces a step took as input, read before the step, or None."""
    ins = inp(step, key)
    if not (isinstance(ins, dict) and ins.get("_") == "list" and ins.get("items")):
        return None
    if ins.get("count") != len(ins["items"]):
        return None
    pts = [it["face"].get("point") for it in ins["items"] if isinstance(it, dict) and it.get("_") == "face"]
    return pts if len(pts) == len(ins["items"]) and all(pts) else None


def emit_shell(step, out, ctx):
    # 20 Dec (StaubsaugerRoboterDockAnschluss Schale1): the opened faces as read before the step
    # come first; the cavity's box missed the top of a lofted body ("no face at")
    pts = (
        _input_face_points(step, "inputEntities") or _opened_faces(step, ctx) or step.get("face_points") or []
    )
    t = expr(step.get("thickness"))
    if not t:
        raise Skip("no thickness expression")
    from f2s.translate.sketch import placed_points

    # 19 Dec (Müllschublade Schale1): points in a placed component's own coordinates
    pts = placed_points(pts, step, ctx)
    params = {"faces": pts, "thickness": t, "direction": "inside"}
    # 19 Dec (TubberFilterBox Schale1): the opened bottom of the box lies where the frame below
    # touches it; without a body the point took the frame's face and shelled the wrong body
    only = _only_body(step, ctx)
    if only:
        params["body"] = only
    out.append({"command": "solid.shell", "params": params})
    return {"faces": len(pts)}


def _undrafted(face, p, n0, nn, tan_a, sign):
    """Where a drafted face's point lay before the draft, or p where that cannot be told.

    A draft tilts each face about its line in the neutral plane, so a point at height h above
    that plane moved by h * tan(angle) across the pull direction: radially for a cone around an
    axis along the pull (a drafted cylinder or chamfer cone), along the in-plane normal for a
    plane. Which way it moved depends on the side Fusion pulled; sign picks one.
    """
    surf = face.get("surface") or {}
    h = sum((p[k] - n0[k]) * nn[k] for k in range(3))
    if surf.get("type") == "Cone" and surf.get("origin") and surf.get("axis"):
        ax = surf["axis"]
        if abs(abs(sum(ax[k] * nn[k] for k in range(3))) - 1.0) > 1e-6:
            return p
        d = [p[k] - surf["origin"][k] for k in range(3)]
    elif surf.get("type") == "Plane" and surf.get("normal"):
        d = list(surf["normal"])
    else:
        return p
    along = sum(d[k] * nn[k] for k in range(3))
    d = [d[k] - along * nn[k] for k in range(3)]
    ln = sum(v * v for v in d) ** 0.5
    if ln < 1e-9:
        return p
    s = sign * abs(h) * tan_a / ln
    return [round(p[k] - s * d[k], 9) for k in range(3)]


def emit_draft(step, out, ctx):
    """A draft about a neutral plane.

    20 Dec (AbsaugungSchlauchAnschluss100mm Verjüngung1, the only draft in the corpus): the
    recorded face points lie on the faces after the draft ("no face at"), so they are moved
    back by the draft. Fusion's pull side is not recorded; the variants with the other pull and
    the other shift, and each face alone (SolidCraft refuses to draft a cone whose apex lies
    between the neutral plane and the face, which Fusion's tangent chain can take in), go to
    the pipeline, which keeps the one closest to Fusion's bodies.
    """
    import math

    pts = step.get("face_points")
    if not pts:
        raise Skip("no face geometry captured")
    a = expr(step.get("angle"))
    if not a:
        raise Skip("no draft angle expression")
    x = step.get("x") or {}
    n0, nn = step.get("neutral_point"), step.get("neutral_normal")
    if not (n0 and nn):
        out.append({"command": "solid.draft", "params": {"faces": pts, "angle": a, "neutral": "XY"}})
        return {"faces": len(pts)}
    rad = (((x.get("props") or {}).get("draftDefinition") or {}).get("angle") or {}).get("value")
    faces = [f for f in x.get("faces") or [] if isinstance(f, dict) and f.get("point")]
    if len(faces) != len(pts) or not isinstance(rad, (int, float)):
        faces = [{"point": q} for q in pts]
        rad = 0.0
    tan_a = math.tan(rad)
    from f2s.translate.sketch import placed_points

    variants = []
    for sign in (1.0, -1.0):
        moved = [_undrafted(f, f["point"], n0, nn, tan_a, sign) for f in faces]
        moved = placed_points(moved, step, ctx)
        for pull in (1.0, -1.0):
            sets = [moved] + ([[q] for q in moved] if 1 < len(moved) <= 4 else [])
            for fs in sets:
                prm = {
                    "faces": fs,
                    "angle": a,
                    "neutral": {"origin": list(n0), "normal": list(nn)},
                    "pull": [pull * v for v in nn],
                }
                only = _only_body(step, ctx)
                if only:
                    prm["body"] = only
                variants.append({"command": "solid.draft", "params": prm})
    out.append(variants[0])
    ctx["draft_variants"] = variants[1:]
    return {"faces": len(pts)}


def emit_offset_faces(step, out, ctx):
    pts = step.get("face_points")
    # Crosslink 2026-11-15: prefer the faces read before the step. The older points lie on the
    # faces after they moved, where the rebuild has nothing yet.
    ins = inp(step, "inputFaces")
    if (
        isinstance(ins, dict)
        and ins.get("_") == "list"
        and ins.get("items")
        and ins.get("count") == len(ins["items"])
    ):
        before = [
            it["face"].get("point") for it in ins["items"] if isinstance(it, dict) and it.get("_") == "face"
        ]
        if len(before) == len(ins["items"]) and all(before):
            pts = before
    if not pts:
        raise Skip("no face geometry captured ({} faces referenced)".format(step.get("face_count", "?")))
    d = expr(step.get("distance"))
    if not d:
        raise Skip("no offset distance expression")
    from f2s.translate.sketch import placed_points

    pts = placed_points(pts, step, ctx)
    params = {"faces": pts, "distance": d}
    # 16 Dec (MFT-Table Flächen versetzen1): the face of an insert lies where another body
    # touches it; without a body the point took the neighbour's face
    only = _only_body(step, ctx)
    if only:
        params["body"] = only
    out.append({"command": "solid.offset_face", "params": params})
    return {"faces": len(pts)}


def emit_delete_faces(step, out, ctx):
    """Delete faces (face.delete, the gap healed by the faces around, as Fusion's Delete Face).

    15 Dec: the extractor records each deleted face with a point on it (x.faces) where the
    step's own face list is empty once the faces are gone. Points inside a placed component are
    in its coordinates and are moved to where the component sits.
    """
    from f2s.translate.sketch import component_placement

    faces = [f for f in (step.get("x") or {}).get("faces") or [] if isinstance(f, dict)]
    pts = [f.get("point") for f in faces]
    if not pts or not all(isinstance(p, list) and len(p) == 3 for p in pts):
        pts = step.get("face_points") or []
    if not pts:
        raise Skip("no face geometry captured ({} faces referenced)".format(step.get("face_count", "?")))
    rows = component_placement(step.get("parent_component"), ctx)
    if rows:
        pts = [
            [round(sum(rows[i][k] * p[k] for k in range(3)) + rows[i][3], 9) for i in range(3)] for p in pts
        ]
    params = {"faces": pts, "heal": True}
    if step.get("name"):
        params["name"] = step["name"]
    out.append({"command": "face.delete", "params": params})
    return {"faces": len(pts)}

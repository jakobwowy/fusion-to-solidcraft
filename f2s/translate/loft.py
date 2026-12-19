# SPDX-License-Identifier: Apache-2.0
"""Loft."""

from f2s.errors import Skip
from f2s.model.values import inp, op_of, prop
from f2s.translate.context import sc_body
from f2s.translate.sketch import match_profiles, target_profiles


def _section_profiles(item):
    """The Fusion profiles one loft section is made of, or None when it is something else."""
    ent = item.get("entity")
    if isinstance(ent, dict) and ent.get("_") == "profile":
        ents = [ent]
    elif isinstance(ent, dict) and ent.get("_") == "list":
        ents = ent.get("items") or []
        if ent.get("count", len(ents)) != len(ents):
            return None
    else:
        return None
    if not ents or any(not isinstance(e, dict) or e.get("_") != "profile" for e in ents):
        return None
    return [
        {"sketch": e.get("sketch"), "area_mm2": e.get("area_mm2"), "centroid_model": e.get("centroid_raw")}
        for e in ents
    ]


def _section_face(item):
    """{point, body} when the loft section is one planar face of a body, else None."""
    ent = item.get("entity")
    if not (isinstance(ent, dict) and ent.get("_") == "face"):
        return None
    f = ent.get("face") or {}
    if (f.get("surface") or {}).get("type") != "Plane" or not f.get("point") or not f.get("body"):
        return None
    return {"point": f["point"], "body": f["body"]}


def _face_body(face, ctx):
    """The body a face record names. A face carries the bare name; where components share it the
    rebuild knows the bodies as "Körper4 [Rotator]", so the one whose extent holds the face wins."""
    name, p = face["body"], face["point"]
    if name in (ctx.get("names") or {}):
        return name
    hits = []
    for b in ctx.get("fusion_bodies") or []:
        bb = b.get("bbox_mm")
        if str(b.get("name", "")).startswith(name + " [") and bb:
            if all(bb[0][k] - 1e-3 <= p[k] <= bb[1][k] + 1e-3 for k in range(3)):
                hits.append(b["name"])
    return hits[0] if len(hits) == 1 else name


def _fill_holes(idx, name, ctx):
    """19 Dec (TubberFilterBox Erhebung1): Fusion lofts the outer loop of a section's profile; a
    ring-shaped profile gives a solid body there, not a wall (11.27e6 mm3 instead of 0.39e6).
    SolidCraft keeps the hole, so the regions inside the hole are named as well: together with
    the ring they are the area of the outer loop."""
    found = target_profiles(name, ctx) or []
    by_outer = {frozenset(f.get("curves") or ()): f.get("index") for f in found if f.get("curves")}
    by_index = {f.get("index"): f for f in found}
    out, todo = list(idx), list(idx)
    while todo:
        f = by_index.get(todo.pop())
        for hole in (f or {}).get("holes") or []:
            inner = by_outer.get(frozenset(hole))
            if inner is None:
                return list(idx)  # a hole no region fills: keep what Fusion named
            if inner not in out:
                out.append(inner)
                todo.append(inner)
    return out


def emit_loft(step, out, ctx):
    """A loft through sketch profiles, each section named by its sketch and profile indices.

    Fusion records each section's profiles by sketch, area and centroid; they are found again
    among the regions SolidCraft sees in the translated sketch. A planar body face is a section by a
    point on it. Curved faces, points, rails, centre lines and end conditions other than free are not translated yet.
    """
    secs = prop(step, "loftSections") or {}
    # the section entities may be recorded under the feature's inputs only (KugelVentil Erhebung1)
    got = inp(step, "loftSections") or {}
    if any(isinstance(i, dict) and i.get("entity") for i in got.get("items") or []):
        secs = got
    items = secs.get("items") or []
    if len(items) < 2 or secs.get("count", len(items)) != len(items):
        raise Skip("loft sections were not recorded")
    rails = prop(step, "centerLineOrRails") or {}
    if rails.get("count"):
        raise Skip("loft with rails or a centre line not translated yet")
    if prop(step, "isClosed") is True:
        raise Skip("closed loft not translated yet")
    sections = []
    for item in sorted(items, key=lambda i: i.get("index", 0)):
        end = (item.get("endCondition") or {}).get("type")
        if end not in (None, "LoftFreeEndCondition"):
            raise Skip(f"loft end condition {end} not translated yet")
        face = _section_face(item)
        if face:
            # 15 Dec: a planar face of a body as a section (KugelVentil, Makita); SolidCraft takes
            # the face's outline, picked by a point on it, and follows the face when it changes
            sections.append({"face": face["point"], "body": sc_body(_face_body(face, ctx), ctx)})
            continue
        profs = _section_profiles(item)
        if not profs:
            raise Skip("a loft section is not a sketch profile or a planar face (a point or a curved face)")
        names = {p["sketch"] for p in profs}
        if len(names) != 1:
            raise Skip("a loft section takes profiles from several sketches")
        name = names.pop()
        if name not in ctx["sketches"]:
            raise Skip(f"needs sketch {name}, which was not translated")
        idx = match_profiles(profs, ctx)
        if not idx:
            raise Skip(f"the profiles of a loft section were not found again in sketch {name}")
        sections.append({"sketch": (ctx.get("sc_sketch") or {}).get(name), "profiles": _fill_holes(idx, name, ctx)})
    params = {"sections": sections, "operation": op_of(step)}
    on = list(dict.fromkeys(sec["body"] for sec in sections if "body" in sec))
    if params["operation"] == "join" and len(on) > 1:
        # Fusion joins a loft between two bodies' faces to both (KugelVentil Erhebung1: Körper4,
        # the loft and Körper6 become one body); SolidCraft would pick one target
        params["targets"] = on
    elif params["operation"] in ("join", "cut", "intersect"):
        # 18 Dec (AbsaugungKugelVentil, Erhebung1 in EndstückWeiblich): a join of sketch
        # profiles without targets merged every body the loft touched, here also Rotator's case
        from f2s.translate.extrude import _targets

        tg = _targets(step, ctx, twins="one")
        if tg:
            params["targets"] = tg
    out.append({"command": "solid.loft", "params": params})
    return {"sections": len(sections)}

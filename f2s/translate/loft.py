# SPDX-License-Identifier: Apache-2.0
"""Loft."""

from f2s.errors import Skip
from f2s.model.values import op_of, prop
from f2s.translate.sketch import match_profiles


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


def emit_loft(step, out, ctx):
    """A loft through sketch profiles, each section named by its sketch and profile indices.

    Fusion records each section's profiles by sketch, area and centroid; they are found again
    among the regions SolidCraft sees in the translated sketch. Sections that are body faces or
    points, rails, centre lines and end conditions other than free are not translated yet.
    """
    secs = prop(step, "loftSections") or {}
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
        profs = _section_profiles(item)
        if not profs:
            raise Skip("a loft section is not a sketch profile (a face or a point)")
        names = {p["sketch"] for p in profs}
        if len(names) != 1:
            raise Skip("a loft section takes profiles from several sketches")
        name = names.pop()
        if name not in ctx["sketches"]:
            raise Skip(f"needs sketch {name}, which was not translated")
        idx = match_profiles(profs, ctx)
        if not idx:
            raise Skip(f"the profiles of a loft section were not found again in sketch {name}")
        sections.append({"sketch": (ctx.get("sc_sketch") or {}).get(name), "profiles": idx})
    out.append({"command": "solid.loft", "params": {"sections": sections, "operation": op_of(step)}})
    return {"sections": len(sections)}

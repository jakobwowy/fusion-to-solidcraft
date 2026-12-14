# SPDX-License-Identifier: Apache-2.0
"""Preparing a loaded timeline document: linked bodies, names, the saved marker."""


def expand_linked(doc):
    """Schema 25 writes the bodies of a linked design once (`linked_sets`) and a marker
    {"linked_set": n} where they stand in a body list; put the records back."""
    sets = doc.get("linked_sets")
    if not isinstance(sets, dict):
        return doc

    def unpack(lst):
        out = []
        for b in lst:
            if isinstance(b, dict) and "linked_set" in b and "name" not in b:
                out.extend(sets.get(str(b["linked_set"])) or [])
            else:
                out.append(b)
        return out

    for rec in doc.get("timeline") or []:
        if isinstance(rec.get("bodies_after"), list):
            rec["bodies_after"] = unpack(rec["bodies_after"])
    if isinstance(doc.get("final_bodies"), list):
        doc["final_bodies"] = unpack(doc["final_bodies"])
    return doc


def _same_bodies(a, b):
    """Two body lists that are the same bodies (name, component, volume)."""

    def sig(lst):
        return sorted(
            ((x.get("name") or ""), (x.get("component") or ""), x.get("volume_mm3") or 0.0)
            for x in lst
            if isinstance(x, dict) and x.get("solid") is not False
        )

    sa, sb = sig(a), sig(b)
    return len(sa) == len(sb) and all(
        x[0] == y[0] and x[1] == y[1] and abs(x[2] - y[2]) <= 1e-6 * max(abs(x[2]), abs(y[2]), 1.0)
        for x, y in zip(sa, sb)
    )


def saved_marker(doc):
    """Crosslink 2026-11-30: (steps active when the design was saved, source) when Fusion's
    timeline marker was not at the end, else None.

    The extractor records the marker (`marker_position`). For a timeline read before it did,
    the marker is found from the bodies: the final state (`final_bodies`, read at the saved
    marker) differs from the state after the last step but equals the state after an earlier
    one. Steps that change no body (a sketch) cannot be told apart there, so the marker is put
    after the last of them, which builds the same bodies.
    """
    tl = doc.get("timeline") or []
    m = doc.get("marker_position")
    if isinstance(m, int) and not isinstance(m, bool):
        return (m, "recorded") if 0 <= m < len(tl) else None
    fb = doc.get("final_bodies")
    if not isinstance(fb, list) or not fb or not tl:
        return None
    measured = [i for i, s in enumerate(tl) if isinstance(s.get("bodies_after"), list)]
    if not measured or measured[-1] != len(tl) - 1 or _same_bodies(tl[-1]["bodies_after"], fb):
        return None
    hits = [i for i in measured if _same_bodies(tl[i]["bodies_after"], fb)]
    return (hits[-1] + 1, "inferred from the final bodies") if hits else None


def disambiguate_bodies(doc):
    """Crosslink 2026-11-15 (evening): give bodies that share a name across components a name
    of their own ("Body1 [Lid]"). Fusion only keeps body names apart inside a component; the
    rebuild pairs bodies by name, and "Body1" of two components was one entry there
    (Skadis Tray: "a body cannot be combined with itself"). -> how many names were split"""
    where = {}

    def walk(o, fn):
        if isinstance(o, dict):
            if (
                isinstance(o.get("name"), str)
                and isinstance(o.get("component"), str)
                and ("bbox_mm" in o or "solid" in o)
                and "entity" not in o
            ):
                fn(o)
            for v in o.values():
                walk(v, fn)
        elif isinstance(o, list):
            for v in o:
                walk(v, fn)

    walk(doc.get("timeline") or [], lambda b: where.setdefault(b["name"], set()).add(b["component"]))
    shared = {n for n, comps in where.items() if len(comps) > 1}

    def rename(b):
        if b["name"] in shared:
            b["name"] = "{} [{}]".format(b["name"], b["component"])

    if shared:
        walk(doc.get("timeline") or [], rename)
    return len(shared)

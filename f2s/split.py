# SPDX-License-Identifier: Apache-2.0
"""Split an assembly's timeline into one timeline per local component.

A Fusion assembly built in one design keeps the history of every local component in one
timeline. Translated as a whole, every feature lands in the root of one SolidCraft design and the
parts cannot be taken out with their history. This module writes, for each component that has
features of its own, a timeline of just that component: its features, the placements and moves
that put it where its features were drawn, and Fusion's bodies filtered to that component. The
translator then builds each part as a design of its own, with its own history, and checks every
step against Fusion's bodies of that part only.

Geometry stays in world coordinates, as recorded: the part is built where it stood in the
assembly while it was modelled. `placement_end` in the manifest is that placement (rows, mm);
its inverse brings the part to its own origin.

What a part timeline holds:
- its own feature steps (`parent_component` is the component), up to its last feature that is
  not a joint; joints and joint origins after that belong to the assembly and are left out;
- a placement record before its first feature, so sketches and picks find the placement;
- every step in that range that moved its placement (own joints and others'), as a joint step
  with only the moves that concern it;
- bodies after each step filtered to the component, the state measured from them.

Steps keep their Fusion index, so reports and frozen-state names still point at the assembly's
timeline. Frozen states and the final geometry are not carried over: they hold the whole
assembly.
"""

import json
import os
import re

from f2s.translate.joint import JOINT_KINDS

PASSIVE = {"JointOrigin"}
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name):
    return _INVALID.sub("_", name).strip() or "component"


def _mat_rows(m):
    return [m[0:3] + [m[3] * 10.0], m[4:7] + [m[7] * 10.0], m[8:11] + [m[11] * 10.0]]


def _state_of(bodies):
    solid = [b for b in bodies if b.get("solid") is not False]
    if not solid:
        return {"solid_bodies": 0, "volume_mm3": 0.0, "area_mm2": 0.0, "bbox_mm": None}
    boxes = [b["bbox_mm"] for b in solid if b.get("bbox_mm")]
    bbox = None
    if boxes:
        bbox = [
            [min(x[0][k] for x in boxes) for k in range(3)],
            [max(x[1][k] for x in boxes) for k in range(3)],
        ]
    return {
        "solid_bodies": len(solid),
        "volume_mm3": round(sum(b.get("volume_mm3") or 0.0 for b in solid), 6),
        "area_mm2": round(sum(b.get("area_mm2") or 0.0 for b in solid), 6),
        "bbox_mm": bbox,
    }


def _foreign_components(obj, own, found, depth=0):
    """Names of other components that a step's recorded inputs mention."""
    if depth > 8:
        return
    if isinstance(obj, dict):
        c = obj.get("component")
        if isinstance(c, str) and c and c != own:
            found.add(c)
        for v in obj.values():
            _foreign_components(v, own, found, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _foreign_components(v, own, found, depth + 1)


def _concerns(path, primary):
    """Whether a move of placement `path` moves the placement `primary`."""
    return bool(path) and (path == primary or primary.startswith(path + "+"))


def _handoffs(tl, comp, first, last):
    """Bodies of `comp` that leave it at another component's step (Fusion made a component from
    them, or another feature took them), and the own steps that only made such bodies.

    -> (steps to drop, body names to strip from every list, [(index, [names])] to remove there,
        [{"body", "step", "to"}] for the manifest)
    """
    prev, vols, creator, changed = set(), {}, {}, {}
    gone_at = []
    for s in tl:
        i = s["index"]
        if i < first or i > last or s.get("suppressed") or not isinstance(s.get("bodies_after"), list):
            continue
        mine = [b for b in s["bodies_after"] if b.get("component") == comp and b.get("solid") is not False]
        cur = {b.get("name") for b in mine}
        own = s.get("parent_component") == comp and s.get("entity") != "Occurrence"
        if own:
            new = cur - prev
            for n in new:
                creator[n] = i
            changed[i] = any(
                abs((b.get("volume_mm3") or 0.0) - vols.get(b.get("name"), b.get("volume_mm3") or 0.0)) > 1e-3
                for b in mine
                if b.get("name") in prev
            )
        else:
            for n in prev - cur:
                v = vols.get(n) or 0.0
                to = [
                    b.get("component")
                    for b in s["bodies_after"]
                    if b.get("component") != comp
                    and abs((b.get("volume_mm3") or 0.0) - v) <= 1e-6 * max(v, 1.0) + 1e-6
                ]
                gone_at.append((i, n, to[0] if to else None))
        vols.update({b.get("name"): b.get("volume_mm3") or 0.0 for b in mine})
        prev = cur
    handed = [{"body": n, "step": i, "to": to} for i, n, to in gone_at]
    by_creator = {}
    for _i, n, _to in gone_at:
        if n in creator:
            by_creator.setdefault(creator[n], set()).add(n)
    made = {}
    for n, i in creator.items():
        made.setdefault(i, set()).add(n)
    drop = {i for i, ns in by_creator.items() if ns == made.get(i) and not changed.get(i)}
    strip = {n for i in drop for n in made[i]}
    removes = {}
    for i, n, _to in gone_at:
        if n not in strip:
            removes.setdefault(i, []).append(n)
    return drop, strip, sorted(removes.items()), handed


def plan(doc):
    """One record per local component with features of its own, in timeline order."""
    tl = doc.get("timeline") or []
    feats = {}
    for s in tl:
        c = s.get("parent_component")
        if c and s.get("entity") != "Occurrence" and not s.get("suppressed"):
            feats.setdefault(c, []).append(s)
    added = {}  # component -> [(index, record)] in timeline order
    for s in tl:
        for a in s.get("occurrences_added") or []:
            if a.get("component") and not a.get("linked"):
                added.setdefault(a["component"], []).append((s["index"], a))
    out = []
    for comp, steps in feats.items():
        modelling = [
            s for s in steps if s.get("entity") not in JOINT_KINDS and s.get("entity") not in PASSIVE
        ]
        if not modelling:
            continue  # only joints: an assembly node, not a part
        first, last = modelling[0]["index"], modelling[-1]["index"]
        places = [(i, a) for i, a in added.get(comp, []) if i <= first]
        if not places:
            places = added.get(comp, [])[:1]
        primary = places[0][1] if places else None
        later = [a.get("full_path") for i, a in added.get(comp, []) if first < i <= last]
        rec = {
            "component": comp,
            "first": first,
            "last": last,
            "steps": len([s for s in steps if s["index"] <= last]),
            "placement": primary.get("full_path") if primary else None,
            "placement_step": places[0][0] if places else None,
            "placements_before": len(places),
            "placements_added_while_modelling": later,
            "group": (primary.get("full_path") or "").split("+")[0].rsplit(":", 1)[0] if primary else comp,
        }
        out.append(rec)
    out.sort(key=lambda r: r["first"])
    return out


def part_timeline(doc, rec):
    """The timeline document of one component (see the module doc)."""
    comp, first, last, primary = rec["component"], rec["first"], rec["last"], rec["placement"]
    tl = doc.get("timeline") or []
    steps, foreign, moves = [], set(), 0
    place_matrix = None
    if primary:
        for s in tl:
            for a in s.get("occurrences_added") or []:
                if a.get("full_path") == primary and isinstance(a.get("after"), list):
                    place_matrix = a["after"]
                    break
            if place_matrix:
                break
    if primary and place_matrix:
        steps.append(
            {
                "index": rec["placement_step"] if rec["placement_step"] is not None else first - 1,
                "name": "placement of " + primary,
                "entity": "JointOrigin",
                "suppressed": False,
                "parent_component": None,
                "occurrences_added": [
                    {"full_path": primary, "component": comp, "linked": False, "after": place_matrix}
                ],
                "split_note": "placement record added by f2s.split",
            }
        )
    end_matrix = place_matrix
    drop, strip, removes, handed = _handoffs(tl, comp, first, last)
    remove_at = dict(removes)
    for s in tl:
        i = s["index"]
        if i < first or i > last or s.get("suppressed") or i in drop:
            continue
        if i in remove_at:
            after = [
                b for b in s.get("bodies_after") or [] if b.get("component") == comp and b.get("name") not in strip
            ]
            steps.append(
                {
                    "index": i,
                    "name": f"bodies leave {comp}",
                    "entity": "RemoveFeature",
                    "suppressed": False,
                    "parent_component": comp,
                    "x": {"props": {"type": "RemoveFeature"}, "inputs": {}},
                    "bodies_after": after,
                    "state": _state_of(after),
                    "split_note": "bodies {} leave the component here (step of {})".format(
                        ", ".join(remove_at[i]), s.get("parent_component") or "the root"
                    ),
                }
            )
        own = s.get("parent_component") == comp and s.get("entity") != "Occurrence"
        moved = [
            mv
            for mv in s.get("occurrences_moved") or []
            if primary and _concerns(mv.get("full_path"), primary)
        ]
        if not own and not moved:
            continue
        if own and s.get("entity") in PASSIVE:
            continue
        r = dict(s)
        if not own:
            # another component's step that moved this one: only the move is kept
            r = {
                "index": i,
                "name": s.get("name"),
                "entity": "Joint",
                "suppressed": False,
                "parent_component": None,
                "split_note": "move of this placement by a step of {}".format(
                    s.get("parent_component") or "the root"
                ),
            }
        r.pop("occurrences_added", None)
        if "occurrences_moved" in s or moved:
            r["occurrences_moved"] = moved
        if moved:
            moves += 1
            for mv in moved:
                if mv.get("full_path") == primary and isinstance(mv.get("after"), list):
                    end_matrix = mv["after"]
        if isinstance(s.get("bodies_after"), list):
            r["bodies_after"] = [
                b for b in s["bodies_after"] if b.get("component") == comp and b.get("name") not in strip
            ]
            r["state"] = _state_of(r["bodies_after"])
        if isinstance(s.get("state_step"), dict):
            r.pop("state_step", None)
        if own:
            _foreign_components(s.get("x"), comp, foreign)
        steps.append(r)
    last_bodies = []
    for r in steps:
        if isinstance(r.get("bodies_after"), list):
            last_bodies = r["bodies_after"]
    out = {k: v for k, v in doc.items() if k not in ("timeline", "final_bodies", "final_state", "mesh_base")}
    out.update(
        {
            "name": comp,
            "split_from": {"design": doc.get("name"), "path": doc.get("path"), "version": doc.get("version")},
            "timeline": steps,
            "timeline_count": len(steps),
            "marker_position": len(steps),
            "final_bodies": last_bodies,
            "final_state": dict(_state_of(last_bodies), scope="component"),
            "components": [c for c in doc.get("components") or [] if c.get("name") == comp],
        }
    )
    mb = doc.get("mesh_base")
    if isinstance(mb, dict) and any(s["index"] == mb.get("index") for s in steps):
        out["mesh_base"] = mb
    info = {
        "steps_kept": len(steps),
        "moves_kept": moves,
        "foreign_components": sorted(foreign),
        "steps_dropped": sorted(drop),
        "bodies_handed_off": handed,
        "bodies_end": len(last_bodies),
        "volume_end_mm3": _state_of(last_bodies)["volume_mm3"],
        "placement_end": _mat_rows(end_matrix) if end_matrix else None,
    }
    return out, info


def split(path, outdir, only=None):
    """Write the part timelines of one assembly and a manifest. -> manifest dict"""
    from f2s.model.load import expand_linked

    with open(path, encoding="utf-8") as fh:
        doc = expand_linked(json.load(fh))
    os.makedirs(outdir, exist_ok=True)
    parts = []
    for rec in plan(doc):
        if only and rec["component"] not in only:
            continue
        part, info = part_timeline(doc, rec)
        fname = safe_name(rec["component"]) + ".timeline.json"
        with open(os.path.join(outdir, fname), "w", encoding="utf-8") as fh:
            json.dump(part, fh, ensure_ascii=False)
        parts.append(dict(rec, file=fname, **info))
    manifest = {
        "design": doc.get("name"),
        "path": doc.get("path"),
        "version": doc.get("version"),
        "source": os.path.abspath(path),
        "parts": parts,
    }
    with open(os.path.join(outdir, "split.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)
    return manifest


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(
        description="split an assembly timeline into one timeline per local component"
    )
    ap.add_argument("timeline", help=".timeline.json of the assembly")
    ap.add_argument("outdir", help="folder for the part timelines and split.json")
    ap.add_argument("--only", nargs="*", help="components to write (default: all)")
    a = ap.parse_args(argv)
    m = split(a.timeline, a.outdir, set(a.only) if a.only else None)
    for p in m["parts"]:
        flags = []
        if p["placements_added_while_modelling"]:
            flags.append("more placements while modelling")
        if p["foreign_components"]:
            flags.append("uses " + ", ".join(p["foreign_components"][:3]))
        print(
            "{:<40} steps {:>3} ({}..{}) moves {} bodies {} {}".format(
                p["component"][:40],
                p["steps_kept"],
                p["first"],
                p["last"],
                p["moves_kept"],
                p["bodies_end"],
                "; ".join(flags),
            )
        )
    print("{} parts written to {}".format(len(m["parts"]), a.outdir))


if __name__ == "__main__":
    main()

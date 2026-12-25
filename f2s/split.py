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


def _same_box(a, b, tol=1e-3):
    if not a or not b:
        return False
    return all(abs(x - y) <= tol for p, q in zip(a, b) for x, y in zip(p, q))


def _arrivals(tl, comp, last):
    """Bodies that come into `comp` from another component (Fusion's "create components from
    bodies", or a body moved into it) before or while it is modelled.

    -> [{"step", "body", "from", "from_body", "siblings", "giver_steps"}]: the step where it
       arrives, the giving component, the giver's own steps that made or changed it (and the
       sketches they use), and the bodies those steps made alongside it, which stay behind.
    """
    out = []
    prev_all = []
    seen_mine = set()
    for s in tl:
        i = s["index"]
        if i > last:
            break
        if s.get("suppressed") or not isinstance(s.get("bodies_after"), list):
            continue
        after = [b for b in s["bodies_after"] if b.get("solid") is not False]
        own = s.get("parent_component") == comp and s.get("entity") != "Occurrence"
        mine = {b.get("name") for b in after if b.get("component") == comp}
        if not own:
            for b in after:
                if b.get("component") != comp or b.get("name") in seen_mine:
                    continue
                v = b.get("volume_mm3") or 0.0
                # by place and volume: Fusion renames bodies when it makes components of them
                giver = [
                    g
                    for g in prev_all
                    if g.get("component") != comp
                    and abs((g.get("volume_mm3") or 0.0) - v) <= 1e-6 * max(v, 1.0) + 1e-6
                    and _same_box(g.get("bbox_mm"), b.get("bbox_mm"))
                ]
                if giver:
                    same = giver[:1]
                    g = (same or giver)[0]
                    out.append({"step": i, "body": b.get("name"), "from": g.get("component"), "from_body": g.get("name")})
        seen_mine |= mine
        prev_all = after
    for arr in out:
        _giver_steps(tl, arr)
    return out


def _giver_steps(tl, arr):
    """Fill in the giver's steps that made or changed the arriving body (see _arrivals)."""
    g, name, a = arr["from"], arr["from_body"], arr["step"]
    prev_vol, steps, made_with = None, [], set()
    for s in tl:
        if s["index"] >= a:
            break
        if s.get("suppressed") or s.get("parent_component") != g or s.get("entity") == "Occurrence":
            continue
        if s.get("entity") in JOINT_KINDS or s.get("entity") in PASSIVE:
            continue
        ba = s.get("bodies_after")
        if not isinstance(ba, list):
            continue
        before_names = set()
        for r in tl:
            if r["index"] >= s["index"]:
                break
            if isinstance(r.get("bodies_after"), list):
                before_names = {b.get("name") for b in r["bodies_after"] if b.get("component") == g}
        mine = [b for b in ba if b.get("component") == g and b.get("name") == name]
        if not mine:
            continue
        v = mine[0].get("volume_mm3") or 0.0
        if prev_vol is None or abs(v - prev_vol) > 1e-3:
            steps.append(s["index"])
            if prev_vol is None:
                made_with = {b.get("name") for b in ba if b.get("component") == g} - before_names - {name}
        prev_vol = v
    sketches = set()
    for s in tl:
        if s["index"] in steps:
            for p in s.get("profiles") or []:
                if isinstance(p, dict) and p.get("sketch"):
                    sketches.add(p["sketch"])
            if isinstance(s.get("sketch"), str):
                sketches.add(s["sketch"])
    for s in tl:
        if (
            s["index"] < a
            and s.get("parent_component") == g
            and s.get("entity") == "Sketch"
            and s.get("name") in sketches
            and (not steps or s["index"] < max(steps))
        ):
            steps.append(s["index"])
    arr["giver_steps"] = sorted(steps)
    arr["siblings"] = sorted(made_with)


def _body_refs(obj, out, depth=0):
    """(name, component or None) of every body a step's recorded inputs mention."""
    if depth > 10:
        return
    if isinstance(obj, dict):
        if isinstance(obj.get("name"), str) and "component" in obj and ("volume_mm3" in obj or "bbox_mm" in obj):
            out.add((obj["name"], obj.get("component")))
        if isinstance(obj.get("body"), str):
            out.add((obj["body"], None))
        for v in obj.values():
            _body_refs(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _body_refs(v, out, depth + 1)


def _helper_bodies(tl, comp, scan, lineage):
    """Bodies of other components that the steps in `scan` use (a face to extrude from, a body
    to combine with). Bodies the part follows anyway (`lineage`: giver -> names) and bodies the
    step itself makes are not helpers. -> [{"step", "body", "from"}]"""
    out, before = [], []
    for s in tl:
        i = s["index"]
        if i > max(scan, default=-1):
            break
        if (
            i in scan
            and isinstance(s.get("x"), dict)
            and s.get("entity") not in JOINT_KINDS
            and s.get("entity") not in PASSIVE
        ):
            g = s.get("parent_component")
            # only where the other body's shape goes into this one: a face used as profile, the
            # bodies of a combine. A face that only bounds an extent is found by its point.
            refs = set()
            props, ins = s["x"].get("props") or {}, s["x"].get("inputs") or {}
            for key in ("profile", "targetBody", "toolBodies"):
                _body_refs(props.get(key), refs)
                _body_refs(ins.get(key), refs)
            followed = {(c, n) for c, ns in lineage.items() for n in ns} | {
                (b.get("component"), b.get("name")) for b in before if b.get("component") == comp
            }
            made = {b.get("name") for b in s.get("bodies_after") or [] if b.get("component") in (comp, g)}
            made -= {b.get("name") for b in before if b.get("component") in (comp, g)}
            for name, c in sorted(refs, key=str):
                if name in made or c == comp:
                    continue
                cand = [
                    b for b in before
                    if b.get("name") == name and b.get("component") != comp and (c is None or b.get("component") == c)
                    and (b.get("component"), name) not in followed
                ]
                hit = {"step": i, "body": name, "from": cand[0].get("component")} if cand else None
                if len({b.get("component") for b in cand}) == 1 and hit not in out:
                    out.append(hit)
        if isinstance(s.get("bodies_after"), list):
            before = s["bodies_after"]
    return out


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
    root = doc.get("name")
    for comp, steps in feats.items():
        if comp == root:
            continue  # the design's own root: assembly level, not a part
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
    # components with no feature of their own whose bodies came from another component
    # (Fusion's "create components from bodies"): a part too, made of the giver's steps
    have = {r["component"] for r in out}
    linked = {a.get("component") for s in tl for a in s.get("occurrences_added") or [] if a.get("linked")}
    seen = []
    for s in tl:
        for b in s.get("bodies_after") or []:
            c = b.get("component")
            if c and c != root and c not in have and c not in linked and c not in seen:
                seen.append(c)
    end = tl[-1]["index"] if tl else 0
    for comp in seen:
        arr = [a for a in _arrivals(tl, comp, end) if a.get("giver_steps")]
        if not arr:
            continue
        at = arr[0]["step"]
        places = added.get(comp, [])[:1]
        primary = places[0][1] if places else None
        out.append(
            {
                "component": comp,
                "first": at,
                "last": at,
                "steps": 0,
                "placement": primary.get("full_path") if primary else None,
                "placement_step": places[0][0] if places else None,
                "placements_before": len(places),
                "placements_added_while_modelling": [],
                "group": (primary.get("full_path") or "").split("+")[0].rsplit(":", 1)[0] if primary else comp,
                "made_by": arr[0]["from"],
            }
        )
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
    arrivals = [a for a in _arrivals(tl, comp, last) if a.get("giver_steps")]
    giver_idx = {i for a in arrivals for i in a["giver_steps"]}
    lineage = {}  # giver component -> body names followed through its steps
    for a in arrivals:
        lineage.setdefault(a["from"], set()).update([a["from_body"]] + a["siblings"])
    # sketches of other components that this one's features use (PlatzHalterGeeetechExtruder
    # extrudes from a sketch of ExtruderMountGeeetech): taken along, they make no bodies
    foreign_sketch = {}
    used = set()
    for s in tl:
        if first <= s["index"] <= last and s.get("parent_component") == comp and not s.get("suppressed"):
            for p in s.get("profiles") or []:
                if isinstance(p, dict) and p.get("sketch"):
                    used.add((p["sketch"], s["index"]))
    for name, at in used:
        own_sk = any(
            r.get("entity") == "Sketch" and r.get("name") == name and r.get("parent_component") == comp
            and r["index"] < at
            for r in tl
        )
        if own_sk:
            continue
        cand = [
            r for r in tl
            if r.get("entity") == "Sketch" and r.get("name") == name and r["index"] < at and not r.get("suppressed")
        ]
        if cand:
            foreign_sketch[cand[-1]["index"]] = cand[-1].get("parent_component")
    for g in set(foreign_sketch.values()):
        if g and g != comp:
            lineage.setdefault(g, set())
    # bodies of other components that this one's features take (a face to extrude from, a
    # body to combine with): built along from their own steps, taken out after the step
    own_idx = {
        s["index"] for s in tl
        if first <= s["index"] <= last and s.get("parent_component") == comp and s.get("entity") != "Occurrence"
    }
    helpers = []
    scan = own_idx | giver_idx
    for _round in range(4):  # a helper may need a helper of its own (AbstandHalter2-0)
        new = []
        for h in _helper_bodies(tl, comp, scan, lineage):
            if any(x["from"] == h["from"] and x["body"] == h["body"] for x in helpers):
                continue
            arr = {"from": h["from"], "from_body": h["body"], "step": h["step"]}
            _giver_steps(tl, arr)
            if arr["giver_steps"]:
                h["giver_steps"] = arr["giver_steps"]
                new.append(h)
        if not new:
            break
        for h in new:
            helpers.append(h)
            giver_idx |= set(h["giver_steps"])
            scan |= set(h["giver_steps"])
            lineage.setdefault(h["from"], set()).add(h["body"])
    help_until = {}  # (giver, body) -> last step that may list it
    for h in helpers:
        key = (h["from"], h["body"])
        help_until[key] = max(help_until.get(key, -1), h["step"])
    track_until = dict(help_until)
    for a in arrivals:
        for n in [a["from_body"]] + a["siblings"]:
            track_until[(a["from"], n)] = max(track_until.get((a["from"], n), -1), a["step"])
    def _helpers_out(s, r, i):
        """After the step that used them, take the helper bodies out again."""
        left = [
            b for b in s.get("bodies_after") or []
            if help_until.get((b.get("component"), b.get("name"))) == i
        ]
        if not left:
            return
        gone = [dict(x, component=comp) for x in left]
        after = [b for b in r.get("bodies_after") or [] if b not in gone]
        steps.append(
            {
                "index": i + 0.5,
                "name": "helper bodies out",
                "entity": "RemoveFeature",
                "suppressed": False,
                "parent_component": comp,
                "x": {"props": {"type": "RemoveFeature"}, "inputs": {}},
                "bodies_after": after,
                "state": _state_of(after),
                "split_note": "bodies of {} used by the step before, not part of {}".format(
                    ", ".join(sorted({b.get("component") for b in left})), comp
                ),
            }
        )

    start = min([first] + sorted(giver_idx) + sorted(foreign_sketch))
    added = []
    if primary and place_matrix:
        added.append({"full_path": primary, "component": comp, "linked": False, "after": place_matrix})
    for g in lineage:
        for s in tl:
            got = [
                x
                for x in s.get("occurrences_added") or []
                if x.get("component") == g and not x.get("linked") and isinstance(x.get("after"), list)
            ]
            if got:
                added.append(dict(got[0]))
                break
    if added:
        at = rec["placement_step"] if rec["placement_step"] is not None else first - 1
        steps.append(
            {
                "index": min(at, start - 1),
                "name": "placement of " + (primary or comp),
                "entity": "JointOrigin",
                "suppressed": False,
                "parent_component": None,
                "occurrences_added": added,
                "split_note": "placement record added by f2s.split",
            }
        )
    end_matrix = place_matrix
    end = tl[-1]["index"] if tl else last
    drop, strip, removes, handed = _handoffs(tl, comp, first, end)
    remove_at = dict(removes)
    arrive_at = {}
    for a in arrivals:
        arrive_at.setdefault(a["step"], []).append(a)
    for s in tl:
        i = s["index"]
        if i in foreign_sketch:
            r = dict(s)
            for k in ("occurrences_added", "occurrences_moved", "state_step"):
                r.pop(k, None)
            if isinstance(s.get("bodies_after"), list):
                r["bodies_after"] = [b for b in s["bodies_after"] if b.get("component") == comp]
                r["state"] = _state_of(r["bodies_after"])
            r["split_note"] = f"sketch of {s.get('parent_component')} that {comp} uses"
            steps.append(r)
            continue
        if i in giver_idx and not s.get("suppressed"):
            g = s.get("parent_component")
            r = dict(s)
            r.pop("occurrences_added", None)
            r.pop("occurrences_moved", None)
            r.pop("state_step", None)
            if isinstance(s.get("bodies_after"), list):
                r["bodies_after"] = [
                    b for b in s["bodies_after"] if b.get("component") == comp and b.get("name") not in strip
                ] + [
                    dict(b, component=comp)
                    for b in s["bodies_after"]
                    if track_until.get((b.get("component"), b.get("name")), -1) >= i
                ]
                r["state"] = _state_of(r["bodies_after"])
            r["split_note"] = f"step of {g} that made a body {comp} receives later"
            steps.append(r)
            _helpers_out(s, r, i)
            continue
        if i in arrive_at and any(a["siblings"] for a in arrive_at[i]):
            # the arriving body under the name it had in the giver, so that only the bodies made
            # alongside it are taken out (Fusion may rename both when it makes the component)
            renamed = {a["body"]: a["from_body"] for a in arrive_at[i]}
            after = [
                dict(b, name=renamed.get(b.get("name"), b.get("name")))
                for b in s.get("bodies_after") or []
                if b.get("component") == comp and b.get("name") not in strip
            ]
            steps.append(
                {
                    "index": i,
                    "name": f"bodies arrive in {comp}",
                    "entity": "RemoveFeature",
                    "suppressed": False,
                    "parent_component": comp,
                    "x": {"props": {"type": "RemoveFeature"}, "inputs": {}},
                    "bodies_after": after,
                    "state": _state_of(after),
                    "split_note": "bodies made alongside stay with "
                    + ", ".join(sorted({a["from"] for a in arrive_at[i]})),
                }
            )
            continue
        if (i < first or i > last) and i not in remove_at or s.get("suppressed") or i in drop:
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
            if i > last:
                continue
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
            ] + [
                dict(b, component=comp)
                for b in s["bodies_after"]
                if track_until.get((b.get("component"), b.get("name")), -1) >= i
            ]
            r["state"] = _state_of(r["bodies_after"])
        if isinstance(s.get("state_step"), dict):
            r.pop("state_step", None)
        if own:
            _foreign_components(s.get("x"), comp, foreign)
        steps.append(r)
        _helpers_out(s, r, i)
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
        "arrivals": arrivals,
        "foreign_sketches": sorted(foreign_sketch),
        "helper_bodies": helpers,
        "bodies_handed_off": handed,
        "bodies_end": len(last_bodies),
        "volume_end_mm3": _state_of(last_bodies)["volume_mm3"],
        "placement_end": _mat_rows(end_matrix) if end_matrix else None,
    }
    return out, info


def merge_early(doc, early):
    """Take the steps before `early`'s stop (an extraction with STOP_AT) from `early`.

    A design with a mesh step is read from behind it (mesh base); the steps before it then have
    no states and no edges. Read again only up to the mesh step, they have both. -> doc
    """
    stop = early.get("stop_at") or early.get("timeline_count") or len(early.get("timeline") or [])
    got = {s["index"]: s for s in early.get("timeline") or [] if s["index"] < stop}
    doc["timeline"] = [got.get(s["index"], s) if s["index"] < stop else s for s in doc.get("timeline") or []]
    doc["early_from"] = {"stop_at": stop, "steps": len(got)}
    return doc


def split(path, outdir, only=None, early=None):
    """Write the part timelines of one assembly and a manifest. -> manifest dict"""
    from f2s.model.load import expand_linked

    with open(path, encoding="utf-8") as fh:
        doc = expand_linked(json.load(fh))
    if early:
        with open(early, encoding="utf-8") as fh:
            doc = merge_early(doc, expand_linked(json.load(fh)))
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
    ap.add_argument("--early", help="timeline read only up to a mesh step (STOP_AT); its steps replace those before it")
    a = ap.parse_args(argv)
    m = split(a.timeline, a.outdir, set(a.only) if a.only else None, a.early)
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

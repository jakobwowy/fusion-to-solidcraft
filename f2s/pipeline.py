# SPDX-License-Identifier: Apache-2.0
"""Translating one design: parameters, steps, structure, face attach, verify."""

import collections
import json
import os
import re
import subprocess
import threading

from f2s import config
from f2s.config import FACE_ATTACH_BUDGET_S, FACE_ATTACH_MAX
from f2s.errors import Skip
from f2s.geometry.frames import frame_normal, to_world
from f2s.geometry.vec import dot
from f2s.model.load import disambiguate_bodies, expand_linked, saved_marker
from f2s.model.values import CM_UNITS, UNITS, order_parameters
from f2s.report import write_design_report
from f2s.state import (
    import_lost,
    lockstep_snaps,
    lockstep_stats,
    lockstep_timeline,
    omit_extent,
    omit_extent_tol,
    omit_offset,
    vol_offset,
)
from f2s.translate.joint import carry_nested, placement_events, settle_from_later
from f2s.translate.registry import HANDLERS
from f2s.verify import cache
from f2s.verify.frozen import use_frozen_state
from f2s.verify.grade import verify
from f2s.verify.lockstep import lockstep
from f2s.verify.match import _without_lost, explain_mismatch, match_bodies, strict
from f2s.verify.session import PrefixRunner, _cli_json, drop_checkpoints, end_session


def _match_inheriting(fb, built, ctx, rec):
    """match_bodies, and when that fails, once more with left-out features handed on to copies.

    17 Dec (Makita's Spiegeln1, MFT-Table's second drawer front, Kabeldurchführung's component
    mirror): a body copied after a cosmetic feature was left out lacks it as well, but only the
    original had the allowance (omit_offset, omit_extent), so the copy never paired and every
    later step fell with it. A body new in this step whose volume is that of a body with a
    left-out feature (to a millionth) is taken as its copy: same volume allowance, and its box may
    be off by the largest shift the feature made, in any direction (the copy may lie turned).
    Kept only when more of Fusion's bodies pair.
    """
    prev = ctx.get("names") or None
    names, ok, groups = match_bodies(fb, built, prev=prev)
    if ok:
        return names, ok, groups
    tid = threading.get_ident()
    off = omit_offset.setdefault(tid, {})
    ext = omit_extent.setdefault(tid, {})
    tol = omit_extent_tol.setdefault(tid, {})
    old = {b.get("name"): b for b in ctx.get("built_before") or []}
    sources = [b for n, b in old.items() if n in off]
    if not sources:
        return names, ok, groups
    saved = (dict(off), dict(tol))
    given = 0
    for b in built:
        n = b.get("name")
        if n in old or n in off or b.get("volume_mm3") is None:
            continue
        for s in sources:
            sv = s.get("volume_mm3")
            # the volume alone (to a millionth): SolidCraft's mirror may merge two faces of
            # the copy into one (Makita: 22 faces against the original's 23, same volume)
            if sv is None:
                continue
            if abs(sv - b["volume_mm3"]) > 1e-6 * abs(sv) + 1e-6:
                continue
            sn = s.get("name")
            shift = max((abs(v) for side in ext.get(sn, ([], [])) for v in side), default=0.0)
            off[n] = off[sn]
            tol[n] = shift + tol.get(sn, 0.0)
            given += 1
            break
    if not given:
        return names, ok, groups
    names2, ok2, groups2 = match_bodies(fb, built, prev=prev)
    if names2.matched <= names.matched:
        off.clear()
        off.update(saved[0])
        tol.clear()
        tol.update(saved[1])
        return names, ok, groups
    rec["omissions_inherited"] = rec.get("omissions_inherited", 0) + given
    return names2, ok2, groups2


def _body_key(b):
    return (round(b.get("volume_mm3") or b.get("volume") or 0, 6), json.dumps(b.get("bbox"), sort_keys=True))


def _note_body_features(before, after, made, ctx):
    """19 Dec: which rebuilt bodies the features a step became created or changed
    (ctx["sc_body_features"] body -> features, ctx["sc_feature_bodies"] feature -> bodies), so a
    body pattern can be tried again as a pattern of those features (f2s.translate.patterns)."""
    if not made or after is None:
        return
    old = {b.get("name"): _body_key(b) for b in before or []}
    touched = [b.get("name") for b in after if old.get(b.get("name")) != _body_key(b)]
    per_body = ctx.setdefault("sc_body_features", {})
    per_feat = ctx.setdefault("sc_feature_bodies", {})
    for f in made:
        per_feat.setdefault(f, set()).update(touched)
    for n in touched:
        per_body.setdefault(n, []).extend(f for f in made if f not in per_body.get(n, []))


def _with_hidden(bodies, ctx):
    """Fusion's bodies plus those of placements it switched off (18 Dec, f2s.translate.
    structure._hidden_now): they are still there, only no longer listed."""
    have = {(b.get("name"), b.get("component")) for b in bodies}
    extra = [b for b in ctx.get("hidden_in_fusion") or [] if (b.get("name"), b.get("component")) not in have]
    return bodies + extra if extra else bodies


def _omit_cosmetic(step, failed_cmds, ctx, rec):
    """16 Dec: a fillet or chamfer the kernel cannot build is left out instead of frozen when it
    changes little in Fusion (below COSMETIC_OMIT_PCT of each body's volume). Freezing replaces
    the bodies with Fusion's geometry and so makes their whole history ineffective (small
    corpus: 41 such steps made 130 translated steps ineffective, 31 of them below 1 %). The
    bodies' volume differences are noted (omit_offset), so later checks allow for the missing
    edge; the final comparison is still made strictly as well. The record keeps what is needed
    to add the feature later (its commands, Fusion's change, the kernel's words).
    -> True when the step was left out
    """
    from f2s.report import classify

    category = classify(rec.get("reason") or "")[0]
    if category not in ("kernel-limit", "kernel-error", "edge-selection"):
        return False
    after = step.get("bodies_after")
    before = ctx.get("fusion_bodies")
    built = ctx.get("built")
    names = ctx.get("names") or {}
    if not isinstance(after, list) or not before or built is None:
        return False
    after = _without_lost([b for b in after if b.get("solid") is not False])
    by_name = {}
    for b in before:
        by_name.setdefault(b.get("name"), []).append(b)
    changes = []
    for b in after:
        olds = by_name.get(b.get("name")) or []
        if len(olds) != 1:
            if any(o.get("volume_mm3") == b.get("volume_mm3") for o in olds):
                continue
            return False  # a new body, or namesakes that cannot be told apart
        o = olds[0]
        dv = (b.get("volume_mm3") or 0.0) - (o.get("volume_mm3") or 0.0)
        if abs(dv) < 1e-9 and o.get("faces") == b.get("faces"):
            continue
        if not o.get("volume_mm3") or abs(dv) > config.COSMETIC_OMIT_PCT / 100.0 * o["volume_mm3"]:
            return False
        if b.get("name") not in names:
            return False
        changes.append((b, names[b.get("name")], dv))
    if not changes:
        return False
    off = omit_offset.setdefault(threading.get_ident(), {})
    if category == "edge-selection" and not any(r in off for _b, r, _dv in changes):
        # an edge pick that finds no single edge is the translator's to fix; only after a
        # feature left out on the same body (its edges are not there to pick) is it left out too
        return False
    ext = omit_extent.setdefault(threading.get_ident(), {})
    saved, saved_ext = dict(off), dict(ext)
    for b, rebuilt, dv in changes:
        off[rebuilt] = off.get(rebuilt, 0.0) - dv  # the rebuild keeps what Fusion took away
        o = by_name[b.get("name")][0]
        ob, nb = o.get("bbox_mm"), b.get("bbox_mm")
        if ob and nb:
            lo, hi = ext.get(rebuilt, ([0.0] * 3, [0.0] * 3))
            ext[rebuilt] = (
                [lo[k] + nb[0][k] - ob[0][k] for k in range(3)],
                [hi[k] + nb[1][k] - ob[1][k] for k in range(3)],
            )
    names2, ok, groups2 = match_bodies(after, built)
    if not ok:
        off.clear()
        off.update(saved)
        ext.clear()
        ext.update(saved_ext)
        return False
    ctx["names"], ctx["groups"] = names2, groups2
    rec.update(
        status="omitted",
        omitted_because=rec.pop("reason", None),
        omitted_after_omission=category == "edge-selection" or None,
        omitted={
            "commands": failed_cmds,
            "bodies": [
                {"fusion": b.get("name"), "rebuilt": r, "volume_mm3": round(dv, 4)} for b, r, dv in changes
            ],
            "volume_pct": round(
                max(
                    100.0 * abs(dv) / max(abs(by_name[b.get("name")][0].get("volume_mm3") or 1.0), 1e-9)
                    for b, _r, dv in changes
                ),
                4,
            ),
        },
        lockstep={
            "fusion_bodies": len(after),
            "built_bodies": len(built),
            "matched": names2.matched,
            "ok": True,
        },
    )
    return True


def _same_bodies(a, b):
    """Do two measurements hold the same bodies (names, volumes)?"""

    def sig(bodies):
        return sorted((x.get("name"), round(x.get("volume_mm3") or 0.0, 3)) for x in bodies or [])

    return sig(a) == sig(b)


def _emit_suppressed(step, kind, cmds, ctx, cli):
    """15 Dec: a feature suppressed in Fusion goes into the rebuild too, suppressed as there,
    so turning it back on works in SolidCraft as in Fusion (21 of the 105 open steps of the
    small corpus). It is translated as usual, built, and its new features are suppressed
    (timeline.suppress by id); the bodies must then be those before it, Fusion's state does
    not change either. The translation may not leave anything in ctx: later steps go on from
    the model without it. -> number of commands added, or 0 (left out as before)
    """
    import copy

    handler = HANDLERS.get(kind)
    if not cli or handler is None or (step.get("state_step") or {}).get("mesh_base"):
        return 0
    mark = len(cmds)
    saved = {k: copy.deepcopy(v) for k, v in ctx.items() if k != "out"}

    def undo():
        del cmds[mark:]
        ctx.clear()
        ctx.update(saved)
        ctx["out"] = cmds
        return 0

    try:
        ctx["out"] = cmds
        handler(step, cmds, ctx)
    except Exception:
        return undo()
    if len(cmds) == mark:
        return undo()
    # by name, not by id: the ids a session gives are not those of a build from nothing
    # (X-Belt-Tensioner: "no feature `136`" in the final build). Each feature command gets a
    # name of its own; one that takes no name leaves the step out.
    feats = [c for c in cmds[mark:] if not c["command"].startswith("sketch.")]
    for k, c in enumerate(feats):
        c["params"] = dict(c.get("params") or {})
        c["params"].setdefault(
            "name",
            "{} (suppressed in Fusion, step {}{})".format(
                step.get("name") or kind, step.get("index"), f", {k + 1}" if len(feats) > 1 else ""
            ),
        )
    before, err = lockstep(cli, cmds[:mark])
    tl0 = len(lockstep_timeline.get(threading.get_ident()) or [])
    if err:
        return undo()
    _b, err = lockstep(cli, cmds)
    tl = lockstep_timeline.get(threading.get_ident()) or []
    names = [t.get("name") for t in tl[tl0:]]
    count = collections.Counter(t.get("name") for t in tl)
    if err or not names or any(not n or count[n] != 1 for n in names):
        return undo()
    cmds.append({"command": "timeline.suppress", "params": {"features": names, "suppressed": True}})
    after, err = lockstep(cli, cmds)
    if err or not _same_bodies(before, after):
        return undo()
    n = len(cmds) - mark
    # 17 Dec: the sketch names it took stay taken. They are in the script now, and a later
    # sketch of the same Fusion name got the same name again (BenchDogProject: two Skizze2,
    # the first suppressed, "another feature is called `Skizze2 (4)`").
    names_taken = set(ctx.get("sketch_names") or ())
    ctx.clear()
    ctx.update(saved)
    if names_taken:
        ctx["sketch_names"] = names_taken
    ctx["out"] = cmds
    ctx["sc_tl_len"] = len(lockstep_timeline.get(threading.get_ident()) or [])
    return n


def _created_component_ids(cli, cmds):
    """The ids SolidCraft gives the components the script creates. -> {name: id}; a name
    created twice is left out (its id would be a guess)."""
    # --allow-errors: a frozen step's leftover feature may fail in the replay (as in lockstep)
    res, err = _cli_json(cli, ["run", "--results", "--allow-errors"], cmds)
    if err or not isinstance(res, list) or len(res) != len(cmds):
        return {}
    ids, seen = {}, collections.Counter()
    for c, r in zip(cmds, res):
        if c.get("command") == "component.create" and isinstance(r, dict) and r.get("component") is not None:
            name = (c.get("params") or {}).get("name")
            seen[name] += 1
            ids[name] = r["component"]
    return {n: i for n, i in ids.items() if seen[n] == 1}


def finish_structure(cmds, ctx, cli):
    """Crosslink 2026-11-15 (evening): give the finished rebuild Fusion's structure.

    After the last step, every rebuilt body that is paired with a Fusion body goes into the
    component Fusion had it in (if the script made that component) and takes Fusion's body
    name. Done at the end, not along the way, so no step in between has to find a body in
    another component. Each of the two is built once and dropped again if the engine refuses.
    """
    fusion, names, groups = ctx.get("fusion_bodies") or [], ctx.get("names") or {}, ctx.get("groups") or {}
    built = {b.get("name") for b in ctx.get("built") or []}
    count = collections.Counter(b.get("name") for b in fusion)
    comps = ctx.get("components") or set()
    report = {"components": sorted(comps)}

    # Crosslink 2026-11-16: a rename at the end can change the bodies. The script names bodies
    # in its earlier commands, and with the new name in place one of them finds another body
    # (a pillar: one body of 5,073 mm3 became two after `body.rename` to "Body1"). So
    # the bodies are measured before, and a move or rename that changes them is taken back.
    def shapes(bodies):
        return sorted(
            (
                b.get("faces") or 0,
                round(b.get("volume_mm3") or 0.0, 2),
                tuple(round(v, 3) for k in ("min", "max") for v in ((b.get("bbox") or {}).get(k) or [])),
            )
            for b in bodies or []
        )

    before, err0 = lockstep(cli, cmds)
    if err0:
        return report
    want_shapes = shapes(before)

    def unchanged(now):
        return shapes(now) == want_shapes

    by_comp = {}
    for fb in fusion:
        n = fb.get("name")
        if count[n] == 1 and n in names and fb.get("component") in comps:
            by_comp.setdefault(fb["component"], []).extend(groups.get(n) or [names[n]])
    # A component the engine cannot tell apart by name (an imported state brought one of the
    # same name) is left out and the others tried again.
    for _ in range(6):
        if not by_comp:
            break
        mark = len(cmds)
        for comp in sorted(by_comp, key=str):
            cmds.append(
                {"command": "component.move_bodies", "params": {"bodies": by_comp[comp], "component": comp}}
            )
        now, err = lockstep(cli, cmds)
        if not err and not unchanged(now):
            del cmds[mark:]
            report["move_error"] = "moving bodies into components changed the bodies"
            break
        if not err:
            report["bodies_moved"] = sum(len(v) for v in by_comp.values())
            report.pop("move_error", None)
            break
        del cmds[mark:]
        report["move_error"] = err
        bad = set(re.findall(r"`([^`]+)`", err.split("component.move_bodies", 1)[-1]))
        # Crosslink 2026-11-30: an imported state can bring a component of the same name as one
        # the script made ("ambiguous component ...; use a numeric component ID"). The script's
        # own component.create answers with its id, which the replay gives it again: move into
        # that id instead of leaving the component out.
        if "ambiguous component" in err and any(isinstance(c, str) and c in bad for c in by_comp):
            ids = _created_component_ids(cli, cmds)
            swapped = {c: ids[c] for c in by_comp if isinstance(c, str) and c in bad and c in ids}
            if swapped:
                by_comp = {swapped.get(c, c): v for c, v in by_comp.items()}
                report["components_by_id"] = len(swapped)
                continue
        hit = [c for c in by_comp if c in bad]
        if not hit:
            break
        for c in hit:
            by_comp.pop(c)

    # A name a removed body had is still held by its Remove feature and cannot be given again.
    gone = {b for c in cmds if c["command"] == "solid.remove" for b in c["params"].get("bodies") or []}
    renames = [
        (names[n], n)
        for n in sorted(n for n in count if n)
        if count[n] == 1
        and n in names
        and n not in groups
        and names[n] != n
        and n not in built
        and n not in gone
        and names[n] not in gone
    ]
    # One refused name must not cost the others: the engine names the body it refuses (a name
    # an earlier, removed body still holds, for one), that rename is left out and the rest tried
    # again, a few times at most.
    for _ in range(5):
        if not renames:
            break
        mark = len(cmds)
        for old, new in renames:
            cmds.append({"command": "body.rename", "params": {"body": old, "name": new}})
        now, err = lockstep(cli, cmds)
        if not err and not unchanged(now):
            # find the renames that leave the bodies alone, one at a time
            del cmds[mark:]
            kept = []
            for old, new in renames[:12]:
                cmds.append({"command": "body.rename", "params": {"body": old, "name": new}})
                now, err = lockstep(cli, cmds)
                if err or not unchanged(now):
                    cmds.pop()
                else:
                    kept.append((old, new))
            report["bodies_renamed"] = len(kept)
            report["renames_dropped_changing_bodies"] = len(renames) - len(kept)
            break
        if not err:
            report["bodies_renamed"] = len(renames)
            report.pop("rename_error", None)
            break
        del cmds[mark:]
        report["rename_error"] = err
        bad = set(re.findall(r"`([^`]+)`", err.split("body.rename", 1)[-1])) - {"body.rename"}
        kept = [(o, n) for o, n in renames if o not in bad and n not in bad]
        if len(kept) == len(renames):
            break
        report["names_kept_from_rebuild"] = (
            report.get("names_kept_from_rebuild", 0) + len(renames) - len(kept)
        )
        renames = kept
    return report


SMOOTH_EDGE = re.compile(r"the edge at \(([-\d.]+), ([-\d.]+), ([-\d.]+)\) is smooth")


def _drop_smooth_edge(cmds, mark, err):
    """The commands without the edge the engine called smooth, or None.

    Fusion's whole-face picks list every edge of the face, also those where it runs on
    tangentially into its neighbour; Fusion passes over them, SolidCraft refuses the call.
    """
    m = SMOOTH_EDGE.search(str(err))
    if not m:
        return None
    at = [float(v) for v in m.groups()]
    out, dropped = [], False
    for c in cmds[mark:]:
        edges = (c.get("params") or {}).get("edges") or []
        keep = [e for e in edges if max(abs(e[k] - at[k]) for k in range(3)) > 2e-3]
        if c["command"] in ("solid.fillet", "solid.chamfer") and len(keep) < len(edges):
            dropped = True
            if keep:
                out.append({"command": c["command"], "params": dict(c["params"], edges=keep)})
            continue
        out.append(c)
    return out if dropped else None


_TWO_BODIES = re.compile(r"lies on edges of \d+ bodies, (.+?): name the one")


def _name_the_body(cli, cmds, mark, err, rec, score):
    """19 Dec (DachFensterStuff Fase1, cableCarWheelAxis Fase4): an edge point lies where two
    bodies touch and SolidCraft asks which body is meant; Fusion's record does not say, and one
    feature may chamfer edges of several bodies. Each edge alone: an ambiguous one is tried on
    each body SolidCraft names and keeps the one whose result pairs best with Fusion's bodies.
    The commands come back grouped by body, for the retries that follow.
    -> (commands, bodies named) or None"""
    if not _TWO_BODIES.search(str(err or "")) or score is None:
        return None
    out, named = [], 0
    for c in cmds[mark:]:
        edges = (c.get("params") or {}).get("edges") or []
        if c["command"] not in ("solid.fillet", "solid.chamfer") or c["params"].get("body"):
            out.append(c)
            continue
        groups = {}
        for e in edges:
            one = dict(c, params=dict(c["params"], edges=[e]))
            _b, e1 = lockstep(cli, cmds[:mark] + [one])
            m = _TWO_BODIES.search(str(e1 or ""))
            body = None
            if m:
                best = None
                for name in [n.strip() for n in re.split(r",| and ", m.group(1)) if n.strip()]:
                    b2, e2 = lockstep(cli, cmds[:mark] + [dict(one, params=dict(one["params"], body=name))])
                    if not e2:
                        sc = score(b2)
                        if best is None or sc > best[0]:
                            best = (sc, name)
                if best is not None:
                    body = best[1]
                    named += 1
            groups.setdefault(body, []).append(e)
        for body, es in groups.items():
            prm = dict(c["params"], edges=es)
            if body is not None:
                prm["body"] = body
            out.append(dict(c, params=prm))
    return (out, named) if named else None


def _pick_draft(cli, cmds, mark, built, err, variants, step, ctx, rec):
    """Of the draft's variants (f2s.translate.edges.emit_draft), keep the one closest to Fusion.

    Closest means the most bodies paired with Fusion's, then the smallest gap between the
    rebuilt and Fusion's total volume. -> (bodies, error)
    """
    fb = step.get("bodies_after")
    if not isinstance(fb, list):
        return built, err
    fbs = _with_hidden(_without_lost([x for x in fb if x.get("solid") is not False]), ctx)
    want = sum(x.get("volume_mm3") or 0.0 for x in fbs)

    def score(b):
        nm, ok, _g = match_bodies(fbs, b)
        vol = sum(x.get("volume_mm3") or 0.0 for x in b)
        return (1 if ok else 0, nm.matched, -abs(vol - want))

    best = None if err else (score(built), cmds[mark:], built, 0)
    for i, v in enumerate(variants, 1):
        b2, e2 = lockstep(cli, cmds[:mark] + [v])
        if e2:
            continue
        sc = score(b2)
        if best is None or sc > best[0]:
            best = (sc, [v], b2, i)
    if best is None:
        return built, err
    cmds[mark:] = best[1]
    if best[3]:
        rec["draft_variant"] = best[3]
        faces = best[1][0]["params"]["faces"]
        if len(faces) < (step.get("face_points") and len(step["face_points"]) or 0):
            rec["draft_faces_dropped"] = len(step["face_points"]) - len(faces)
    return best[2], None


def _chamfer_sides_swapped(cmds):
    """The chamfer commands with their two distances swapped, or None if none has two."""
    out = [
        dict(c, params=dict(c["params"], distance=c["params"]["distance2"], distance2=c["params"]["distance"]))
        if c["command"] == "solid.chamfer"
        and c["params"].get("distance2") is not None
        and c["params"].get("distance2") != c["params"].get("distance")
        else c
        for c in cmds
    ]
    return out if out != cmds else None


def _chamfer_per_edge(cmds):
    """Each two-distance chamfer split into one command per edge, or None if there is none to
    split (an edge given as {body, index} is kept whole)."""
    out, split = [], False
    for c in cmds:
        p = c.get("params") or {}
        es = p.get("edges") or []
        if (
            c.get("command") == "solid.chamfer"
            and p.get("distance2") is not None
            and p.get("distance2") != p.get("distance")
            and len(es) > 1
            and all(isinstance(e, list) for e in es)
        ):
            out.extend(dict(c, params=dict(p, edges=[e])) for e in es)
            split = True
        else:
            out.append(c)
    return out if split else None


def _pick_chamfer_sides(cli, cmds, mark, fusion, off, max_edges=8):
    """Choose per edge which face takes a two-distance chamfer's first distance, edge by edge,
    keeping a swap where it brings the centres of mass nearer Fusion's.
    -> (commands, bodies, off) or None if no choice came nearer."""
    mine = _chamfer_per_edge(cmds[mark:])
    if not mine:
        return None
    at = [i for i, c in enumerate(mine) if c["command"] == "solid.chamfer" and c["params"].get("distance2") is not None]
    if len(at) > max_edges:
        return None
    best, best_b, best_off = mine, None, None
    b0, e0 = lockstep(cli, cmds[:mark] + mine)
    if e0:
        return None
    best_b, best_off = b0, _com_off(fusion, b0)
    if best_off is None:
        return None
    for i in at:
        trial = list(best)
        trial[i] = _chamfer_sides_swapped([best[i]])[0]
        b2, e2 = lockstep(cli, cmds[:mark] + trial)
        o2 = None if e2 else _com_off(fusion, b2)
        if o2 is not None and o2 < best_off - 1e-4:
            best, best_b, best_off = trial, b2, o2
    if best_off < off - 1e-3:
        return best, best_b, best_off
    return None


def _com_off(fusion, built):
    """How far the built bodies' centres of mass lie from Fusion's, summed over Fusion's bodies,
    each paired with the built body nearest in volume; None if a centre is missing."""
    total = 0.0
    for fb in fusion or []:
        fc, fv = fb.get("center_of_mass"), fb.get("volume_mm3")
        if not fc or fv is None or fb.get("solid") is False:
            continue
        cands = [b for b in built or [] if b.get("center_of_mass") and b.get("volume_mm3") is not None]
        if not cands:
            return None
        b = min(cands, key=lambda b: abs(b["volume_mm3"] - fv))
        total += sum((b["center_of_mass"][i] - fc[i]) ** 2 for i in range(3)) ** 0.5
    return total


def _retry_edges(cli, cmds, mark, built, err, rec, score=None):
    """Retry a fillet or chamfer the engine refused. -> (bodies, error)

    First without the edges it calls smooth (up to 8), then one edge per command: SolidCraft
    blends all edges of one call together and can give up joining their ends ("the fillet is
    larger than the faces beside its edges allow") where the same edges one after the other
    build what Fusion had. The commands are replaced only when a retry builds; the lockstep
    comparison that follows still decides whether the result is Fusion's.
    """
    named = _name_the_body(cli, cmds, mark, err, rec, score)
    if named is not None:
        cmds[mark:], rec["bodies_named"] = named
        built, err = lockstep(cli, cmds)
        if not err:
            return built, None
    mine, first = cmds[mark:], err
    # 19 Dec (CNC MinenHalter Fase1, 0.7 x 6 mm): which face takes the first of two chamfer
    # distances is not recorded and SolidCraft's choice can be the other face; 6 mm on the
    # 1.3 mm wide step does not fit. The sides swapped build exactly Fusion's volume.
    swapped = _chamfer_sides_swapped(mine)
    if swapped:
        b2, e2 = lockstep(cli, cmds[:mark] + swapped)
        if not e2:
            cmds[mark:] = swapped
            rec["chamfer_sides_swapped"] = True
            return b2, None
    smooth = 0
    while err and smooth < 8:
        fewer = _drop_smooth_edge(cmds[:mark] + mine, mark, err)
        if fewer is None or not fewer:
            break
        smooth += 1
        mine = fewer
        built, err = lockstep(cli, cmds[:mark] + mine)
    if err and "tangent_chain: false" in str(err):
        # 18 Dec (BeltTension Abrundung1): SolidCraft's tangent propagation took in more than
        # Fusion's chain did; Fusion's edge points already list every edge it blended, so the
        # picked edges alone may be Fusion's fillet. The lockstep comparison decides.
        flat = [
            dict(c, params=dict(c["params"], tangent_chain=False))
            if c["command"] in ("solid.fillet", "solid.chamfer")
            else c
            for c in mine
        ]
        b2, e2 = lockstep(cli, cmds[:mark] + flat)
        if not e2:
            mine, built, err = flat, b2, None
            rec["tangent_chain_off"] = True
    if err:
        split = []
        for c in mine:
            edges = (c.get("params") or {}).get("edges") or []
            if c["command"] not in ("solid.fillet", "solid.chamfer") or len(edges) < 2:
                split.append(c)
                continue
            split.extend({"command": c["command"], "params": dict(c["params"], edges=[e])} for e in edges)
        if len(split) == len(mine):
            return built, first
        built, err = lockstep(cli, cmds[:mark] + split)
        if err:
            return built, first
        mine = split
        rec["edges_one_by_one"] = True
    cmds[mark:] = mine
    rec.update(commands=len(mine), refused_together=str(first)[:200])
    if smooth:
        rec["smooth_edges_dropped"] = smooth
    return built, None


MAX_PARTIAL_EDGE_SETS = 6


def _edge_sets_apart(cli, cmds, mark):
    """Which edge sets of a refused fillet or chamfer build on their own. -> (kept, failed)

    21 Dec (KabelClip Fase3, two sets): Fusion builds all sets in one operation, here each set
    is its own command; one set the kernel refuses took the others with it. Each set is tried
    after the ones that built, in timeline order."""
    mine = cmds[mark:]
    if not 1 < len(mine) <= MAX_PARTIAL_EDGE_SETS or any(
        c["command"] not in ("solid.fillet", "solid.chamfer") for c in mine
    ):
        return [], mine
    kept, failed = [], []
    for c in mine:
        _b, e = lockstep(cli, cmds[:mark] + kept + [c])
        (failed if e else kept).append(c)
    return kept, failed


def _keep_partial(kept, cmds, ctx, cli, rec, step):
    """Put the edge sets that build back after the rest of the feature was left out. The
    allowance for the missing edges (omit_offset) shrinks by what they took off each body.
    -> True when kept; else nothing changes"""
    if not kept or ctx.get("built") is None:
        return False
    built, err = lockstep(cli, cmds + kept)
    if err or built is None:
        return False
    old = {b.get("name"): b.get("volume_mm3") or 0.0 for b in ctx["built"]}
    new = {b.get("name"): b.get("volume_mm3") or 0.0 for b in built}
    if set(old) != set(new):
        return False
    off = omit_offset.setdefault(threading.get_ident(), {})
    saved = dict(off)
    for nm in (b["rebuilt"] for b in rec["omitted"]["bodies"]):
        if nm in new:
            off[nm] = off.get(nm, 0.0) + new[nm] - old[nm]
    after = _without_lost([b for b in step.get("bodies_after") or [] if b.get("solid") is not False])
    names, ok, groups = match_bodies(_with_hidden(after, ctx), built)
    if not ok:
        off.clear()
        off.update(saved)
        return False
    cmds.extend(kept)
    ctx.update(built=built, names=names, groups=groups)
    rec["omitted"]["edge_sets_kept"] = len(kept)
    rec["commands"] = len(kept)
    return True


def _drop_if_no_effect_in_fusion(step, cmds, mark, ctx, cli, rec):
    """Leave out a translated step that changed no solid body in Fusion. -> True if left out

    A feature Fusion could not compute (a join beside the body, a sick feature kept in the
    timeline) leaves the bodies as they were; built here it adds material and every later step
    compares against the wrong body. When Fusion says the step changed nothing and the rebuild
    without it pairs with Fusion's bodies, its commands go.
    """
    st = step.get("state_step") or {}
    after = step.get("bodies_after")
    if not (
        rec.get("status") == "translated"
        and rec.get("lockstep")
        and not rec["lockstep"]["ok"]
        and st.get("unchanged")
        and isinstance(after, list)
        and len(cmds) > mark
    ):
        return False
    trial = cmds[:mark]
    built, err = lockstep(cli, trial)
    if err or built is None:
        return False
    solid = _without_lost([b for b in after if b.get("solid") is not False])
    names, ok, groups = match_bodies(solid, built)
    if not ok:
        return False
    before = rec["lockstep"]
    del cmds[mark:]
    ctx.update(built=built, names=names, groups=groups)
    rec.update(
        status="no-effect",
        left_out="changes no solid body in Fusion, but did here",
        commands=0,
        lockstep_before_freeze=before,
        lockstep={
            "fusion_bodies": len(solid),
            "built_bodies": len(built),
            "matched": names.matched,
            "ok": True,
        },
    )
    return True


def translate(doc, with_constraints=False, cli=None):
    """Timeline document -> (command script, coverage report)."""
    # before the renaming below, which leaves `final_bodies` as they are
    marker = saved_marker(doc)
    shared_names = disambiguate_bodies(doc)
    cmds = []
    steps = []
    cmd_end = []  # len(cmds) after each step
    ctx = {
        "sketches": set(),
        "constraints": with_constraints,
        "cli": cli,
        "src_dir": doc.get("_dir"),
        "schema": doc.get("schema"),
        "timeline": doc.get("timeline") or [],
        # a part split out of an assembly (f2s.split): one component's bodies only
        "split_part": bool(doc.get("split_from")),
    }
    vol_offset[threading.get_ident()] = {}
    omit_offset[threading.get_ident()] = {}
    omit_extent[threading.get_ident()] = {}
    omit_extent_tol[threading.get_ident()] = {}
    import_lost[threading.get_ident()] = []

    # Fusion's auto-named model parameters ("d4") are driven by features, not set by hand, so
    # they cannot be re-created as inputs. Where a user parameter leans on one, substitute its
    # measured value: the number survives even though the link to the feature does not.
    model = {m["name"]: m for m in doc.get("model_parameters", []) if m.get("name")}
    user_names = {p["name"] for p in doc.get("parameters", [])}
    substituted = {}
    # 21 Dec (SeitRegalFürIkeaKisten `brettTiefe`, DewaltTauchsägeSchieneSystem `parallelStangenDM`):
    # a model parameter renamed by hand is a dimension other features refer to by that name. Not
    # defined here, every such feature failed with "unknown parameter". It becomes a parameter of
    # its own, so those features follow it in SolidCraft as they do in Fusion.
    named_model = [
        dict(m, comment=m.get("comment") or "model parameter in Fusion")
        for n, m in model.items()
        if not re.fullmatch(r"d\d+(_\d+)*", n) and n not in user_names and m.get("expression")
    ]
    user_names |= {m["name"] for m in named_model}

    def resolve(expression):
        if not expression:
            return expression, []
        used = []

        def sub(m):
            tok = m.group(0)
            if tok in user_names or tok in UNITS or tok not in model:
                return tok
            val = model[tok].get("value")
            if val is None:
                return tok
            used.append(tok)
            # Fusion reports lengths in centimetres; parameters here are written in mm.
            unit = (model[tok].get("unit") or "").strip()
            return (
                "({} {})".format(
                    round(val * (10.0 if unit in CM_UNITS else 1.0), 9), "mm" if unit in CM_UNITS else unit
                ).rstrip()
                if unit
                else f"({round(val, 9)})"
            )

        return re.sub(r"\b[A-Za-z_]\w*\b", sub, expression), used

    for p in order_parameters(list(doc.get("parameters", [])) + named_model):
        expression, used = resolve(p["expression"])
        prm = {"name": p["name"], "expression": expression}
        if p.get("unit"):
            prm["unit"] = p["unit"]
        elif p.get("unit") == "":
            # A count ("3 blocks"). Left out, the engine takes it as a length in mm, and
            # `42 * count * 1 mm` then comes out as an area, which it refuses.
            prm["unit"] = ""
        if p.get("comment"):
            prm["comment"] = p["comment"]
        if used:
            substituted[p["name"]] = used
        cmds.append({"command": "parameters.add", "params": prm})

    # Crosslink 2026-11-15 (night): a parameter the engine refuses ("cannot add a length and
    # a ...") made every later build of the script fail, so not one step of such a design could
    # be checked (LCD_ender_mount: 2 of 25). Build the parameters alone first and leave out the
    # ones that are refused; what used them falls back to its measured value or fails by itself.
    dropped_params = []
    if cli and cmds:
        for _ in range(600):
            _b, err = lockstep(cli, cmds)
            m = re.search(r"step (\d+) \(parameters\.add\)", err or "")
            if not m or not (1 <= int(m.group(1)) <= len(cmds)):
                break
            bad = cmds.pop(int(m.group(1)) - 1)
            dropped_params.append(
                {
                    "name": bad["params"].get("name"),
                    "expression": bad["params"].get("expression"),
                    "error": err[:160],
                }
            )

    place_events = placement_events(doc.get("timeline"))
    step_pos = {id(s): k for k, s in enumerate(doc.get("timeline") or [])}
    for step in doc.get("timeline", []):
        kind = step.get("entity") or "unknown"
        rec = {"index": step.get("index"), "name": step.get("name"), "entity": kind}

        if step.get("suppressed"):
            got = _emit_suppressed(step, kind, cmds, ctx, cli)
            if got:
                rec.update(status="translated", suppressed_in_fusion=True, commands=got)
            else:
                rec.update(status="skipped", reason="suppressed in Fusion")
            steps.append(rec)
            # cmd_end must hold one entry per timeline step: the saved marker is looked up in
            # it by step number, and a skipped step left out shifted it (or ran past its end).
            cmd_end.append(len(cmds))
            continue

        st0 = step.get("state_step") or {}
        if st0.get("covered_by") is not None:
            # Crosslink 2026-11-21 (schema 26, mesh base): a step before the last mesh step of
            # a design that was modelled on top of a converted mesh. Fusion's state after that
            # step holds what this one made; the step itself has no recipe here.
            rec.update(
                status="frozen",
                frozen_file=None,
                left_out="in the mesh base state of step {}".format(st0["covered_by"]),
            )
            steps.append(rec)
            cmd_end.append(len(cmds))
            continue

        handler = None if st0.get("mesh_base") else HANDLERS.get(kind)
        mark = len(cmds)
        failed_cmds = None
        partial_kept = None  # edge sets of a refused fillet or chamfer that build alone
        # what stands before this step: a frozen state undoes the step, and then only these exist
        ctx["built_before"] = ctx.get("built")
        names_before, groups_before = ctx.get("names"), ctx.get("groups")
        ctx.pop("text_native", None)
        detail = {}
        checked_now = False
        own_back = []
        if kind != "Sketch":
            from f2s.translate.sketch import own_component_sketches

            own_back = own_component_sketches(step.get("parent_component"), ctx)
            if handler is not None:
                from f2s.translate.sketch import replace_moved_sketches

                redrawn = replace_moved_sketches(step, cmds, ctx)
                if redrawn:
                    # drawn before the step's own commands: they stay if the step fails
                    own_back = [(nm, v) for nm, v in own_back if nm not in redrawn]
                    mark = len(cmds)
                    rec["sketches_redrawn"] = redrawn
        try:
            ctx["out"] = cmds
            if handler is None:
                # no recipe for this kind of step; a frozen state may still stand in for it below
                if st0.get("mesh_base"):
                    raise Skip("mesh base: the model after the mesh steps comes from Fusion")
                raise Skip(f"no mapping for {kind} yet")
            detail = handler(step, cmds, ctx) or {}
            rec.update(
                status="carried" if detail.get("carried") else "translated",
                commands=len(cmds) - mark,
                **detail,
            )
        except Skip as e:
            del cmds[mark:]  # never leave half a feature behind
            rec.update(status="untranslated", reason=str(e))
        except Exception as e:
            del cmds[mark:]
            rec.update(status="error", reason=f"{type(e).__name__}: {e}")
        override = ctx.pop("sketch_override", None)
        if override:
            # 17 Dec: an earlier sketch of the same name stood in for this step (f2s.translate.sketch)
            from f2s.translate.sketch import use_version

            use_version(override[0], override[1], ctx)
            rec["sketch_namesake"] = "earlier"
        if own_back:
            from f2s.translate.sketch import use_version

            for nm, ver in own_back:
                use_version(nm, ver, ctx)
            rec.setdefault("sketch_namesake", "own component")

        # Crosslink 2026-11-15, lockstep: build after every translated step and compare with
        # what Fusion had at the same point. That names the step that goes wrong instead of
        # leaving a wrong final volume, tells which rebuilt body is which Fusion body (later
        # steps refer to bodies by name), and a step the engine refuses is taken out again so
        # the script as a whole still builds.
        if cli and rec.get("status") == "translated" and len(cmds) > mark:
            built, err = lockstep(cli, cmds)
            if err and kind in ("FilletFeature", "ChamferFeature"):
                fb_now = step.get("bodies_after")

                def _score(b, fb_now=fb_now):
                    if not isinstance(fb_now, list):
                        return 0
                    fbs = _with_hidden(_without_lost([x for x in fb_now if x.get("solid") is not False]), ctx)
                    nm, ok, _g = match_bodies(fbs, b)
                    return nm.matched + (1000 if ok else 0)

                built, err = _retry_edges(cli, cmds, mark, built, err, rec, score=_score)
            if err and kind == "HoleFeature" and "counterbore depth" in str(err):
                from f2s.translate.holes import counterbore_as_cut

                alt = counterbore_as_cut(cmds[mark:])
                if alt:
                    b2, e2 = lockstep(cli, cmds[:mark] + alt)
                    if not e2:
                        cmds[mark:] = alt
                        built, err = b2, None
                        rec["counterbore_as_cut"] = True
            if not err and kind == "ChamferFeature" and isinstance(step.get("bodies_after"), list):
                # 21 Dec (WerkzeugKisteZubehör Winkelhalter Fase1, 2 x 5 mm): which face takes the
                # first distance is not recorded; the sides swapped have the same volume, so the
                # lockstep passed and the next fillet missed its edges. The centre of mass tells.
                alt = _chamfer_sides_swapped(cmds[mark:])
                off = _com_off(step["bodies_after"], built) if alt else None
                if off is not None and off > 1e-3:
                    b2, e2 = lockstep(cli, cmds[:mark] + alt)
                    off2 = None if e2 else _com_off(step["bodies_after"], b2)
                    if off2 is not None and off2 < off - 1e-3:
                        cmds[mark:] = alt
                        built, off = b2, off2
                        rec["chamfer_sides_swapped"] = True
                    if off > 1e-3:
                        # the edges may want different faces first (a slot's floor and ceiling)
                        picked = _pick_chamfer_sides(cli, cmds, mark, step["bodies_after"], off)
                        if picked:
                            cmds[mark:], built, _ = picked
                            rec["chamfer_sides_per_edge"] = True
            if err and kind == "HoleFeature" and "Omit from_position" in str(err):
                alt = []
                for c in cmds[mark:]:
                    pr = dict(c.get("params") or {})
                    if pr.pop("from_position", None):
                        pr["measure_from"] = "position"
                    alt.append(dict(c, params=pr))
                b2, e2 = lockstep(cli, cmds[:mark] + alt)
                cmds[mark:] = alt
                built, err = b2, e2
            variants = ctx.pop("draft_variants", None)
            if kind == "DraftFeature" and variants:
                built, err = _pick_draft(cli, cmds, mark, built, err, variants, step, ctx, rec)
            if err:
                if kind in ("FilletFeature", "ChamferFeature"):
                    failed_cmds = cmds[mark:]  # what a left-out cosmetic feature would add later
                    kept, refused = _edge_sets_apart(cli, cmds, mark)
                    if kept and refused:
                        partial_kept, all_sets, failed_cmds = kept, failed_cmds, refused
                del cmds[mark:]
                rec.update(status="build-failed", reason=err)
                if kind == "Sketch":
                    # a later feature must not reach for a sketch that is not in the script
                    nm = (step.get("sketch") or {}).get("name")
                    ctx["sketches"].discard(nm)
                    (ctx.get("sc_sketch") or {}).pop(nm, None)
                    vers = (ctx.get("sketch_versions") or {}).get(nm)
                    if vers:
                        vers.pop()
            else:
                # Which of the rebuild's features this step became: a later pattern names them.
                tl = lockstep_timeline.get(threading.get_ident()) or []
                seen = ctx.setdefault("sc_tl_len", 0)
                made = [t.get("name") for t in tl[seen:] if t.get("type") != "Sketch" and t.get("name")]
                ctx["sc_tl_len"] = len(tl)
                if made:
                    ctx.setdefault("sc_features", {})[step.get("name")] = made
                if detail.get("drop_doubles"):
                    # A late import whose file holds the whole model: of the bodies that just
                    # came in, those that are bodies Fusion already had before this step are
                    # doubles of what the script built itself. Take them out again.
                    old = {b.get("name") for b in ctx.get("built") or []}
                    fresh = [b for b in built if b.get("name") not in old]
                    dn, _, dg = match_bodies(ctx.get("fusion_bodies") or [], fresh)
                    doubles = sorted({b for n in dn for b in (dg.get(n) or [dn[n]])})
                    if doubles:
                        from f2s.remove import remove_commands

                        n_rm = len(cmds)
                        cmds.extend(remove_commands(doubles, "double at step {}".format(step.get("index"))))
                        built2, err2 = lockstep(cli, cmds)
                        if err2:
                            del cmds[n_rm:]
                        else:
                            built = built2
                            rec["doubles_removed"] = len(doubles)
                _note_body_features(ctx.get("built"), built, made, ctx)
                ctx["built"] = built
                fb = step.get("bodies_after")
                if isinstance(fb, list):
                    checked_now = True
                    fb = _with_hidden(_without_lost([b for b in fb if b.get("solid") is not False]), ctx)
                    names, ok, groups = _match_inheriting(fb, built, ctx, rec)
                    if (
                        not ok
                        and kind.endswith("PatternFeature")
                        and len(built) > len(fb)
                        and names.matched == len(fb)
                    ):
                        # Fusion lets single instances of a pattern be switched off, and the
                        # timeline does not say which. Every Fusion body has its partner, so
                        # the bodies left over are those instances: take them out again.
                        used = {b for n in names for b in (groups.get(n) or [names[n]])}
                        extra = [b.get("name") for b in built if b.get("name") not in used]
                        from f2s.remove import remove_commands

                        n_rm = len(cmds)
                        cmds.extend(
                            remove_commands(
                                extra, "pattern instance off at step {}".format(step.get("index"))
                            )
                        )
                        built2, err2 = lockstep(cli, cmds)
                        if err2:
                            del cmds[n_rm:]
                        else:
                            built = built2
                            names, ok, groups = match_bodies(fb, built)
                            rec["pattern_instances_removed"] = len(extra)
                    if not ok and kind.endswith("PatternFeature"):
                        # 19 Dec (AbsaugungMotorUndFilterEinheit C-Anordnung1): copies of a
                        # filleted loft turned by some angles cannot be measured by the kernel;
                        # repeating the features that built the body makes each fillet in place.
                        from f2s.translate.patterns import as_feature_pattern

                        alt = as_feature_pattern(cmds[mark:], ctx)
                        if alt:
                            keep = cmds[mark:]
                            cmds[mark:] = alt
                            built2, err2 = lockstep(cli, cmds)
                            names2 = ok2 = groups2 = None
                            if not err2:
                                names2, ok2, groups2 = _match_inheriting(fb, built2, ctx, rec)
                            if err2 or names2.matched <= names.matched:
                                cmds[mark:] = keep
                                lockstep(cli, cmds)
                                rec["feature_pattern_tried"] = (err2 or "no closer to Fusion")[:200]
                            else:
                                built, names, ok, groups = built2, names2, ok2, groups2
                                ctx["built"] = built
                                rec["feature_pattern"] = alt[0]["params"]["features"]
                    if not ok:
                        # 16 Dec: a feature in a component placed more than once (f2s.twins)
                        from f2s.twins import twin_commands, twin_copies

                        copies = twin_copies(step, fb, built, names, ctx)
                        if copies:
                            n0 = len(cmds)
                            cmds.extend(twin_commands(copies, step.get("index")))
                            built2, err2 = lockstep(cli, cmds)
                            names2 = ok2 = groups2 = None
                            if not err2:
                                names2, ok2, groups2 = _match_inheriting(fb, built2, ctx, rec)
                            if err2 or names2.matched <= names.matched:
                                del cmds[n0:]
                                rec["twins_tried"] = (err2 or "no closer to Fusion")[:200]
                            else:
                                built, names, ok, groups = built2, names2, ok2, groups2
                                ctx["built"] = built
                                rec["twins_copied"] = len(copies)
                    if not ok and kind in ("FilletFeature", "ChamferFeature"):
                        # 18 Dec (Schleifauflage45Grad Fase1): edges of picked faces go without
                        # tangent propagation (f2s.translate.edges._tangent_param), but Fusion had
                        # it on and its chain reached two tangent edges beyond the faces
                        off = [
                            k
                            for k in range(mark, len(cmds))
                            if (cmds[k].get("params") or {}).get("tangent_chain") is False
                        ]
                        sets = step.get("edge_sets") or []
                        if off and sets and all(es.get("tangent_chain") is not False for es in sets):
                            saved = [dict(cmds[k]) for k in off]
                            for k in off:
                                prm = dict(cmds[k]["params"])
                                prm.pop("tangent_chain")
                                cmds[k] = dict(cmds[k], params=prm)
                            built2, err2 = lockstep(cli, cmds)
                            names2 = ok2 = groups2 = None
                            if not err2:
                                names2, ok2, groups2 = _match_inheriting(fb, built2, ctx, rec)
                            if err2 or names2.matched <= names.matched:
                                for k, c in zip(off, saved):
                                    cmds[k] = c
                                rec["tangent_chain_on_tried"] = (err2 or "no closer to Fusion")[:200]
                            else:
                                built, names, ok, groups = built2, names2, ok2, groups2
                                ctx["built"] = built
                                rec["tangent_chain_on"] = True
                    ctx["names"] = names
                    ctx["groups"] = groups
                    rec["lockstep"] = {
                        "fusion_bodies": len(fb),
                        "built_bodies": len(built),
                        "matched": names.matched,
                        "ok": ok,
                    }
                    if not ok:
                        rec["lockstep"]["why"] = explain_mismatch(fb, built, names, groups)
        native_text = ctx.pop("text_native", None)
        if native_text and rec.get("status") == "translated" and (rec.get("lockstep") or {}).get("ok", True):
            rec["text_as"] = "text"
        if (
            cli
            and native_text
            and (rec.get("status") == "build-failed" or (rec.get("lockstep") and not rec["lockstep"]["ok"]))
        ):
            # 16 Dec: the SolidCraft text did not come out as Fusion's letters: the outline instead
            tried = (rec.get("reason") or "letters do not match Fusion's")[:200]
            del cmds[mark:]
            ctx.update(built=ctx.get("built_before"), names=names_before, groups=groups_before, out=cmds)
            ctx["text_outline_only"] = True
            try:
                handler(step, cmds, ctx)
                built, err = lockstep(cli, cmds)
            except Skip as e:
                built, err = None, str(e)
            finally:
                ctx.pop("text_outline_only", None)
            fb = step.get("bodies_after")
            if err or not isinstance(fb, list):
                del cmds[mark:]
                rec.update(status="build-failed", reason=err or tried)
            else:
                fb = _without_lost([b for b in fb if b.get("solid") is not False])
                names, ok, groups = match_bodies(fb, built)
                ctx.update(built=built, names=names, groups=groups)
                rec.pop("reason", None)
                rec.update(
                    status="translated",
                    commands=len(cmds) - mark,
                    text_as="outline",
                    text_native_tried=tried,
                    lockstep={
                        "fusion_bodies": len(fb),
                        "built_bodies": len(built),
                        "matched": names.matched,
                        "ok": ok,
                    },
                )
                if not ok:
                    rec["lockstep"]["why"] = explain_mismatch(fb, built, names, groups)
                checked_now = True
        if cli and (
            rec.get("status") in ("untranslated", "build-failed", "error")
            or (rec.get("lockstep") and not rec["lockstep"]["ok"])
        ):
            before_freeze = rec.get("lockstep")
            if _drop_if_no_effect_in_fusion(step, cmds, mark, ctx, cli, rec):
                checked_now = True
            elif failed_cmds and _omit_cosmetic(step, failed_cmds, ctx, rec):
                checked_now = True
                if partial_kept and not _keep_partial(partial_kept, cmds, ctx, cli, rec, step):
                    # the sets that built cannot stay: the whole feature is left out as before
                    rec["omitted"]["commands"] = all_sets
                # where in SolidCraft's timeline it belongs, for adding it later in its place
                _b, terr = lockstep(cli, cmds)
                if not terr:
                    rec["omitted"]["timeline_position"] = len(
                        lockstep_timeline.get(threading.get_ident()) or []
                    )
            elif use_frozen_state(step, cmds, mark, ctx, cli, rec):
                checked_now = True
                # what the rebuilt step got wrong, before Fusion's state replaced it
                if before_freeze and before_freeze is not rec.get("lockstep"):
                    rec["lockstep_before_freeze"] = before_freeze
        # where each placement is now (schema 30), for later placements of the same component
        places = ctx.setdefault("placements", {})
        carry_nested(places, step.get("occurrences_moved"))
        for a in (step.get("occurrences_added") or []) + (step.get("occurrences_moved") or []):
            if a.get("full_path") and isinstance(a.get("after"), list) and len(a["after"]) == 16:
                places[a["full_path"]] = (a.get("component"), a["after"])
        settle_from_later(places, place_events, step_pos[id(step)])
        if isinstance(step.get("bodies_after"), list):
            ctx["fusion_bodies"] = _with_hidden(
                _without_lost([b for b in step["bodies_after"] if b.get("solid") is not False]), ctx
            )
            if not checked_now and ctx.get("built") is not None:
                # No build at this step, but Fusion may have renamed a body or moved it into
                # a component: pair the names again against what stands in the rebuild.
                ctx["names"], _, ctx["groups"] = match_bodies(ctx["fusion_bodies"], ctx["built"])
        steps.append(rec)
        cmd_end.append(len(cmds))

    # 16 Dec: cosmetic features left out along the way, tried again at the end of the timeline
    added_later = None
    # (a design saved with its marker rolled back: only in their place, before the marker; the
    # marker below moves on by what was inserted before it)
    if cli and any(x.get("status") == "omitted" for x in steps):
        from f2s.addlater import add_omitted_later

        try:
            added_later = add_omitted_later(cmds, steps, ctx, cli, only_in_place=marker is not None)
        except Exception as e:
            added_later = {"error": f"{type(e).__name__}: {e}"}

    finish = finish_structure(cmds, ctx, cli) if cli and ctx.get("built") else {}

    # Crosslink 2026-11-30: a design saved with its timeline marker rolled back is, in Fusion,
    # the state at the marker; the steps after it wait in the timeline. Roll the rebuild's
    # marker to the same place, or its result holds what those steps make and Fusion does not.
    rolled = None
    if marker is not None:
        kept, source = marker
        rolled = {"fusion_steps_kept": kept, "fusion_steps": len(steps), "source": source}
        if cli:
            res, err = (
                _cli_json(cli, ["eval"], cmds[: cmd_end[kept - 1]]) if kept else ({"timeline": []}, None)
            )
            if not err and isinstance(res, dict):
                n = len(res.get("timeline") or [])
                # features put back in their place before the marker (f2s.addlater)
                n += sum(k for p, k in (added_later or {}).get("inserted") or [] if p <= n)
                cmds.append({"command": "timeline.roll_to", "params": {"position": n}})
                rolled["features_kept"] = n
            else:
                rolled["error"] = (err or "no output")[:200]

    # A step Fusion computed to nothing ("no-effect") is rebuilt faithfully by leaving it out.
    done = sum(1 for s in steps if s["status"] in ("translated", "carried", "no-effect"))
    frozen = sum(1 for s in steps if s["status"] == "frozen")
    no_effect = sum(1 for s in steps if s["status"] == "no-effect")
    checked = [s["lockstep"]["ok"] for s in steps if s.get("lockstep")]
    # 16 Dec: which translated steps a frozen one makes ineffective, and how much stays editable
    try:
        from f2s.impact import editability

        edit = editability(doc.get("timeline") or [], steps)
    except Exception as e:
        edit = {"error": f"{type(e).__name__}: {e}"}
    omitted = [x for x in steps if x.get("status") in ("omitted", "approximated")]

    def _final_ok(strict_check):
        def check():
            if not doc.get("timeline") and doc.get("final_bodies") == []:
                # 18 Dec (MFT-CNC_WechselträgerHolder): an empty design, no steps and no bodies in
                # Fusion; the empty rebuild is exactly that, not a mismatch
                return True
            return bool(
                ctx.get("built") is not None
                and ctx.get("fusion_bodies")
                and not (rolled and "features_kept" not in rolled)
                and (
                    match_bodies(ctx["fusion_bodies"], ctx["built"])[1]
                    # 15 Dec (X-Belt-Tensioner): a Snapshot as the last step was recorded with the
                    # assembly in its saved position, 20 mm off; the design itself ends where the
                    # rebuild does. Fusion's final bodies are the design's end state.
                    or _matches_final(doc, ctx["built"])
                )
            )

        if strict_check:
            with strict():
                return check()
        return check()

    report = {
        "editability": edit,
        "lockstep_steps": len(checked),
        "lockstep_ok": sum(1 for v in checked if v),
        "first_divergence": next(
            (s["name"] for s in steps if s.get("lockstep") and not s["lockstep"]["ok"]), None
        ),
        "bodies_lost_on_import": len(import_lost.get(threading.get_ident()) or []),
        "design": doc.get("name"),
        "path": doc.get("path"),
        "units": doc.get("units"),
        "parameters": len(doc.get("parameters", [])),
        "steps_total": len(steps),
        "steps_translated": done,
        "steps_frozen": frozen,
        "steps_no_effect": no_effect,
        "coverage": round(done / len(steps), 4) if steps else 0.0,
        "commands": len(cmds),
        "substituted_model_params": substituted,
        "structure": finish,
        "marker_rolled_back": rolled,
        "parameters_refused": dropped_params,
        # Fusion's manifest volume is of the visible bodies; the rebuild holds the hidden ones
        # too. With hidden bodies the last body comparison is the judge, not the volume.
        "fusion_hidden_bodies": sum(1 for b in ctx.get("fusion_bodies") or [] if b.get("visible") is False),
        # The last step's bodies are the design's final state only with the marker at the end.
        # 16 Dec: compared strictly, without allowing for cosmetic features left out
        "final_bodies_match": _final_ok(strict_check=True),
        "final_match_except_omitted": _final_ok(strict_check=False) if omitted else None,
        "steps_omitted": sum(1 for x in steps if x.get("status") == "omitted"),
        "steps_approximated": sum(1 for x in steps if x.get("status") == "approximated"),
        "added_later": added_later,
        "body_names_shared_across_components": shared_names,
        "steps": steps,
    }
    return {"commands": cmds}, report


def _matches_final(doc, built):
    """Do the rebuilt bodies pair up with Fusion's final bodies (the marker at the end)?"""
    fb = doc.get("final_bodies")
    if not isinstance(fb, list) or not fb:
        return False
    if doc.get("marker_position") is not None and doc.get("timeline_count") is not None:
        if doc["marker_position"] < doc["timeline_count"] - 1:
            return False
    return match_bodies([b for b in fb if b.get("solid") is not False], built)[1]


def _body_sig(cli, cmds, runner=None, at=0):
    """The bodies' names, volumes, areas and boxes. With a runner, cmds[:at] comes from its saved state."""
    if runner is not None and at > 0:
        d, err = runner.run(["eval"], cmds, at)
    else:
        d, err = _cli_json(cli, ["eval"], cmds)
    if err or not isinstance(d, dict):
        return None
    sig = []
    for b in d.get("bodies") or []:
        bb = b.get("bbox") or {}
        sig.append(
            (
                b.get("name"),
                b.get("volume_mm3") or 0.0,
                b.get("area_mm2") or 0.0,
                list(bb.get("min") or []) + list(bb.get("max") or []),
            )
        )
    return sorted(sig, key=lambda t: (str(t[0]), t[1]))


def _same_sig(a, b):
    if a is None or b is None or len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x[0] != y[0] or len(x[3]) != len(y[3]):
            return False
        for u, v in ((x[1], y[1]), (x[2], y[2])):
            if abs(u - v) > max(1e-4, 1e-6 * abs(u)):
                return False
        if any(abs(u - v) > 1e-4 for u, v in zip(x[3], y[3])):
            return False
    return True


def _sketch_points(cmds, i, frame, limit=3):
    """World points of what is drawn in the sketch made by command i (first few)."""
    pts = []
    for c in cmds[i + 1 :]:
        if not c["command"].startswith("sketch.") or c["command"] == "sketch.create":
            break
        p = c.get("params") or {}
        for q in [p.get("center")] + list((p.get("points") or [])[:1]) + [p.get("start")]:
            if (
                isinstance(q, (list, tuple))
                and len(q) >= 2
                and all(isinstance(v, (int, float)) for v in q[:2])
            ):
                pts.append(to_world(frame, q))
        if len(pts) >= limit:
            break
    return pts[:limit]


def attach_faces(cmds, cli):
    """-> (commands, {"tried", "attached", ...}). The commands are the input when nothing held."""
    runner = PrefixRunner(cli) if cli else None
    try:
        # 15 Dec: checking all attachments together first did not pay: in 6 of 6 designs one
        # of them changed the bodies, so each is still checked on its own
        return _attach_faces(cmds, cli, runner)
    finally:
        if runner is not None:
            runner.close()


def _attach_faces(cmds, cli, runner):
    stats = {"tried": 0, "attached": 0}
    cand = [
        i
        for i, c in enumerate(cmds)
        if c["command"] == "sketch.create"
        and isinstance((c.get("params") or {}).get("plane"), dict)
        and "x_dir" in c["params"]["plane"]
        and "face" not in c["params"]["plane"]
        and set(c["params"]) <= {"plane", "name"}
    ]
    if not cand or not any(not c["command"].startswith("sketch.") for c in cmds[: cand[-1]]):
        return cmds, stats
    if len(cand) > FACE_ATTACH_MAX:
        stats["skipped"] = f"{len(cand)} sketches"
        return cmds, stats
    t0 = cache.clock()  # engine seconds, also those replayed from the cache
    before = _body_sig(cli, cmds)
    if before is None:
        return cmds, stats
    if cache.clock() - t0 > FACE_ATTACH_BUDGET_S / 6.0:
        stats["skipped"] = f"build takes {cache.clock() - t0:.0f} s"
        return cmds, stats
    new = [dict(c) for c in cmds]
    why = collections.Counter()
    stats["why_not"] = why
    shift = 0
    done = []
    for i0 in cand:
        i = i0 + shift
        if cache.clock() - t0 > FACE_ATTACH_BUDGET_S:
            stats["out_of_time"] = True
            break
        if not any(not c["command"].startswith("sketch.") for c in new[:i]):
            continue  # nothing built yet: there is no face to sit on
        fr = new[i]["params"]["plane"]
        xf, of = fr["x_dir"], fr.get("origin") or [0.0, 0.0, 0.0]
        nf = frame_normal(fr)
        stats["tried"] += 1
        # which faces lie in the sketch's plane and look the same way: ask for the bodies there
        # are at this point of the script, then for their faces
        res, err = runner.run(
            ["run", "--results"],
            new[:i] + [{"command": "inspect.measure", "params": {"names_only": True}}],
            i,
        )
        try:
            bodies = [b["name"] for b in res[-1]["bodies"]][:40]
        except Exception:
            why[re.sub(r"step \d+ ", "", str(err or "no body list"))[:200]] += 1
            continue
        if not bodies:
            continue
        res, err = runner.run(
            ["run", "--results"],
            new[:i] + [{"command": "model.faces", "params": {"body": b}} for b in bodies],
            i,
        )
        if err or not isinstance(res, list):
            why[re.sub(r"step \d+ ", "", str(err or "no face list"))[:200]] += 1
            continue
        near = _sketch_points(new, i, fr, 8) or [list(of)]
        mid = [sum(q[k] for q in near) / len(near) for k in range(3)]
        faces = []
        for rb in res[-len(bodies) :]:
            for f in (rb or {}).get("faces") or []:
                n, q = f.get("plane_normal"), f.get("point")
                if not n or not q or dot(n, nf) < 0.999999:
                    continue
                if abs(dot([q[k] - of[k] for k in range(3)], nf)) > 1e-5:
                    continue
                c = f.get("centroid") or q
                faces.append((sum((c[k] - mid[k]) ** 2 for k in range(3)), rb.get("body"), f))
        if not faces:
            why["no face in the sketch's plane"] += 1
            continue
        faces.sort(key=lambda t: t[0])
        for _d, body, f in faces[:2]:
            probe = new[:i] + [
                {
                    "command": "sketch.create",
                    "params": {
                        "plane": {"face": f["point"], "body": body, "index": f["index"]},
                        "project_edges": False,
                        **{k: v for k, v in new[i]["params"].items() if k == "name"},
                    },
                }
            ]
            res1, err = runner.run(["run", "--results"], probe, i)
            if err or not isinstance(res1, list) or not isinstance(res1[-1], dict):
                why[re.sub(r"step \d+ ", "", str(err or "no reply"))[:200]] += 1
                continue
            if res1[-1].get("attachment") != "exact_face" or res1[-1].get("sketch") is None:
                why["attachment: {}".format(res1[-1].get("attachment"))] += 1
                continue
            sid = res1[-1]["sketch"]
            res2, err = runner.run(
                ["run", "--results"],
                probe + [{"command": "timeline.inspect", "params": {"feature": sid}}],
                i,
            )
            if err or not isinstance(res2, list):
                why[re.sub(r"step \d+ ", "", str(err or "no reply"))[:200]] += 1
                continue
            try:
                pdef = res2[-1]["definition"]["plane"]
                pl = pdef["plane"]
                xa, ya, oa = pl["x_dir"], pl["y_dir"], pl["origin"]
            except Exception:
                why["no plane in the reply"] += 1
                continue
            na = frame_normal(pl)
            if dot(nf, na) < 0.999999 or abs(dot([of[k] - oa[k] for k in range(3)], na)) > 1e-6:
                why["other side of the face" if dot(nf, na) < 0 else "not this plane"] += 1
                continue
            # 20 Dec: SolidCraft gives a new attachment an anchor of its own (x_axis [-1, 0] on some
            # faces) and reports the plane with it applied, while timeline.edit sets the anchor
            # against the face's base frame. Taking the reported plane for the base turned such
            # sketches by 180 deg (Makita adapter, Skizze4); go back to the base frame first.
            anc = pdef.get("anchor") or {}
            a, b = (anc.get("x_axis") or [1.0, 0.0])[:2]
            cx, cy = (anc.get("coordinates") or [0.0, 0.0])[:2]
            xb = [a * xa[k] - b * ya[k] for k in range(3)]
            yb = [b * xa[k] + a * ya[k] for k in range(3)]
            edit = None
            # the anchor's coordinates: tried in the base frame, then along the anchored axes
            for ob, ax2 in (
                ([oa[k] - cx * xb[k] - cy * yb[k] for k in range(3)], (xb, yb)),
                ([oa[k] - cx * xa[k] - cy * ya[k] for k in range(3)], None),
            ):
                d = [of[k] - ob[k] for k in range(3)]
                xy = [dot(xf, xb), dot(xf, yb)]
                co = [dot(d, xb), dot(d, yb)] if ax2 else None
                if co is None:
                    # coordinates along the anchored axes: those of the new anchor
                    c_, s_ = xy
                    xn = [c_ * xb[k] + s_ * yb[k] for k in range(3)]
                    yn = [-s_ * xb[k] + c_ * yb[k] for k in range(3)]
                    co = [dot(d, xn), dot(d, yn)]
                cand_edit = {
                    "command": "timeline.edit",
                    "params": {
                        "feature": sid,
                        "set": {
                            "plane.anchor.x_axis": [round(xy[0], 12), round(xy[1], 12)],
                            "plane.anchor.coordinates": [round(co[0], 9), round(co[1], 9)],
                        },
                    },
                }
                res3, err = runner.run(
                    ["run", "--results"],
                    probe + [cand_edit, {"command": "sketch.inspect", "params": {"sketch": sid}}],
                    i,
                )
                try:
                    # sketch.inspect gives the frame with the anchor applied; timeline.inspect does not
                    p3 = res3[-1]["plane"]
                except Exception:
                    continue
                # the sketch must now lie in Fusion's frame: same x axis, same origin
                if (
                    dot(p3["x_dir"], xf) > 0.999999
                    and sum((p3["origin"][k] - of[k]) ** 2 for k in range(3)) < 1e-10
                ):
                    edit = cand_edit
                    break
            if edit is None:
                why["anchor does not give Fusion's frame"] += 1
                continue
            trial = new[:i] + [probe[-1], edit] + new[i + 1 :]
            # each attachment on its own must leave the bodies as they were (one that does not
            # used to take all the others of the design down with it)
            if not _same_sig(before, _body_sig(cli, trial, runner, i)):
                why["bodies differ with it"] += 1
                continue
            new = trial
            shift += 1
            done.append(i)
            break
    if not done:
        return cmds, stats
    if _same_sig(before, _body_sig(cli, new, runner, done[0])):
        stats["attached"] = len(done)
        return new, stats
    # the bodies differ with the attachments in: keep the script as it was
    stats["reverted"] = len(done)
    return cmds, stats


def _save_design(cli, out_path, sc_path):
    """Build the script once more and save the design as .sc. -> (stdout, replay errors or None)

    Kept in the disk cache with the saved file itself, keyed by the script's content.
    """
    from f2s.verify import cache

    try:
        with open(out_path, encoding="utf-8") as fh:
            script = json.load(fh)
    except (OSError, ValueError):
        script = None
    if script is None:
        return _save_design_engine(cli, out_path, sc_path)
    got = cache.call(
        "save", cli, script, lambda: list(_save_design_engine(cli, out_path, sc_path)), saves=sc_path
    )
    return got[0], got[1]


def _save_design_engine(cli, out_path, sc_path):
    replay_errors = None
    r = subprocess.run(
        [cli, "run", os.path.abspath(out_path), "--save", os.path.abspath(sc_path), "--results"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        cwd=os.path.dirname(cli) or None,
    )
    if r.returncode != 0 and not os.path.exists(sc_path):
        # SolidCraft writes nothing when a feature fails on replay; keep the design
        # anyway (the bodies are what was measured) and say so in the report.
        replay_errors = (r.stderr or "").strip()[:800]
        r = subprocess.run(
            [
                cli,
                "run",
                os.path.abspath(out_path),
                "--save",
                os.path.abspath(sc_path),
                "--results",
                "--allow-errors",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            cwd=os.path.dirname(cli) or None,
        )
    return r.stdout, replay_errors


def fusion_repair_first(path, doc):
    """What Fusion itself shows wrong in this design, or None when it is sound or unchecked.

    16 Dec: the finding of tools/fusion_health_check.py lies beside the extract as
    <design>.health.json (beside the real file when the corpus links to it), or in the extract
    as `fusion_health`. Warnings and errors of timeline items and linked designs not at their
    latest version count; suppressed and rolled back items do not. A finding for another
    version of the design than the one extracted does not count.
    """
    h = doc.get("fusion_health")
    if not isinstance(h, dict):
        side = os.path.realpath(path)
        side = side[: -len(".timeline.json")] + ".health.json" if side.endswith(".timeline.json") else None
        if not side or not os.path.exists(side):
            return None
        with open(side, encoding="utf-8") as fh:
            h = json.load(fh)
    if h.get("design_version") not in (None, doc.get("version")):
        return None
    faults = [
        f
        for f in h.get("faults") or []
        if f.get("state") in ("WarningFeatureHealthState", "ErrorFeatureHealthState")
    ]
    stale = h.get("out_of_date_links") or []
    if not faults and not stale:
        return None
    return {"checked": h.get("checked"), "faults": faults, "out_of_date_links": stale}


def one(path, out_path, cli, do_verify, with_constraints=False, export_step=None):
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    expand_linked(doc)
    lockstep_snaps.pop(threading.get_ident(), None)
    lockstep_stats.pop(threading.get_ident(), None)
    end_session()
    drop_checkpoints()
    doc["_dir"] = os.path.dirname(os.path.abspath(path))
    repair = fusion_repair_first(path, doc)
    if repair:
        # 16 Dec, Jakob: a design Fusion itself shows faults in is not migrated; it is repaired in
        # Fusion first (tools/fusion_health_check.py finds them). No script, the report says why.
        report = {
            "design": doc.get("name"),
            "path": doc.get("path"),
            "fusion_repair_first": repair,
            "steps_total": len(doc.get("timeline") or []),
            "steps_translated": 0,
            "steps": [],
            "commands": 0,
            "coverage": 0.0,
        }
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump({"commands": []}, fh)
        with open(out_path[: -len(".json")] + ".coverage.json", "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
        write_design_report(report, os.path.splitext(out_path)[0])
        return report
    script, report = translate(doc, with_constraints, cli if cli and os.path.exists(cli) else None)
    # Crosslink 2026-11-15 (evening): a design without a timeline (direct modelling, or an
    # imported file kept as it came) has no history in Fusion either, and one with mesh
    # features has a timeline Fusion cannot be rolled back through, so none of its steps
    # could be read. The migration of both is the geometry itself, as one Import feature: the
    # complete final state the extractor wrote (schema 22, hidden bodies included), or else
    # the STEP file of the safety export (visible bodies).
    if isinstance(doc.get("final_bodies"), list) and doc["final_bodies"]:
        # Crosslink 2026-11-16: the volume of all bodies at the end of the timeline, hidden ones
        # included (schema 23). The export manifest's volume is of the visible bodies only.
        report["fusion_final_volume_mm3"] = sum(b.get("volume_mm3") or 0.0 for b in doc["final_bodies"])
        report["fusion_final_bodies"] = len(doc["final_bodies"])
    elif isinstance(doc.get("final_bodies"), list):
        report["fusion_final_bodies"] = 0
    if isinstance(doc.get("final_meshes"), list):
        report["fusion_final_meshes"] = len(doc["final_meshes"])
    if doc.get("mesh_base"):
        report["mesh_base"] = doc["mesh_base"]
    final = os.path.join(doc["_dir"], (doc.get("final_state") or {}).get("file") or "")
    whole = (
        final
        if (doc.get("final_state") or {}).get("file") and os.path.exists(final)
        else (export_step if export_step and os.path.exists(export_step) else None)
    )
    if whole and (not doc.get("timeline") or doc.get("rollback_skipped")):
        fb = doc.get("final_bodies")
        # Crosslink 2026-11-16: a design of mesh bodies only has a final STEP file without a
        # single solid, which SolidCraft refuses; its migration is the meshes alone.
        mesh_only = whole == final and isinstance(fb, list) and not fb
        cmds = [] if mesh_only else [{"command": "file.insert_step", "params": {"path": whole}}]
        meshes_wanted = 0
        for m in doc.get("final_meshes") or []:
            mp = os.path.join(doc["_dir"], m.get("file") or "")
            if m.get("file") and os.path.exists(mp):
                cmds.append({"command": "file.insert_mesh", "params": {"path": mp}})
                meshes_wanted += 1
        if whole == final and isinstance(doc.get("final_meshes"), list):
            report["import_meshes"] = {"fusion": len(doc["final_meshes"]), "inserted": meshes_wanted}
        script = {"commands": cmds}
        report.update(
            direct_import=True,
            commands=len(cmds),
            import_source="final state" if whole == final else "safety export",
            no_history_because=doc.get("timeline_error") or doc.get("rollback_skipped") or "empty timeline",
        )
        if not doc.get("timeline"):
            report["coverage"] = 1.0
        if whole == final and isinstance(fb, list) and cli and os.path.exists(cli) and cmds:
            built, err = lockstep(cli, cmds)
            if not err:
                # surface bodies (a sheet of an imported assembly) come through STEP as well,
                # so all of Fusion's bodies are compared here, not only the solids
                names, ok, _g = match_bodies(fb, built)
                unmeasured = 0
                if not ok:
                    # A surface body SolidCraft imports but cannot measure (no extent, no
                    # volume) has nothing to be paired by; it counts as there when the bodies
                    # left over on both sides are of that kind and equally many.
                    used = {b for pr in names.pairs or [] if pr for b in pr}
                    f_left = [b for k, b in enumerate(fb) if not (names.pairs or [None] * len(fb))[k]]
                    s_left = [b for b in built if b.get("name") not in used]
                    if (
                        f_left
                        and len(f_left) == len(s_left)
                        and all(b.get("solid") is False for b in f_left)
                        and all(not (b.get("bbox") or {}).get("min") for b in s_left)
                    ):
                        ok, unmeasured = True, len(f_left)
                if not ok:
                    report["import_why"] = explain_mismatch(fb, built, names, _g)
                report["import_bodies"] = {
                    "fusion": len(fb),
                    "built": len(built),
                    "matched": names.matched,
                    "ok": ok,
                }
                if unmeasured:
                    report["import_bodies"]["surface_bodies_unmeasured"] = unmeasured
                # a design imported whole has no step to compare after: the import is its end
                report["final_bodies_match"] = ok

    if (
        config.FACE_ATTACH
        and cli
        and os.path.exists(cli)
        and not report.get("direct_import")
        and isinstance(script, dict)
        and script.get("commands")
    ):
        try:
            script["commands"], fa = attach_faces(script["commands"], cli)
            if fa.get("tried") or fa.get("skipped"):
                report["face_sketches"] = fa
        except Exception as e:
            report["face_sketches"] = {"error": f"{type(e).__name__}: {e}"}

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(script, fh, indent=2)
    with open(os.path.splitext(out_path)[0] + ".coverage.json", "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    if do_verify:
        report["verify"] = verify(cli, out_path)
        # Crosslink 2026-11-15: keep the design itself, not only the script that makes it, so
        # it can be opened in SolidCraft: <design>.sc next to the script. Partial rebuilds are
        # saved too; the report says which they are.
        sc_path = os.path.splitext(out_path)[0] + ".sc"
        if (report["verify"] or {}).get("bodies") or (report["verify"] or {}).get("meshes"):
            try:
                # Crosslink 2026-11-16: --results instead of --quiet: file.insert_step answers
                # with warnings (a body imported as surfaces, a body left out and why), which
                # are SolidCraft's own reasons for an import that differs from Fusion.
                stdout, replay_errors = _save_design(cli, out_path, sc_path)
                if replay_errors is not None:
                    report["sc_replay_errors"] = replay_errors
                warned = []
                try:
                    results = json.loads(stdout)
                except Exception:
                    results = []
                for k, res in enumerate(results if isinstance(results, list) else []):
                    if isinstance(res, dict) and res.get("warnings"):
                        warned.append(
                            {
                                "command": k,
                                "file": os.path.basename(res.get("path") or ""),
                                "count": len(res["warnings"]),
                                "warnings": [str(w)[:400] for w in res["warnings"][:8]],
                            }
                        )
                if warned:
                    report["import_warnings"] = warned
            except Exception:
                pass
            report["sc_file"] = os.path.basename(sc_path) if os.path.exists(sc_path) else None
        elif os.path.exists(sc_path):
            os.remove(sc_path)  # a design file from an earlier run that no longer builds
        with open(os.path.splitext(out_path)[0] + ".coverage.json", "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    if lockstep_stats.get(threading.get_ident()):
        report["checks"] = lockstep_stats.pop(threading.get_ident())
    lockstep_snaps.pop(threading.get_ident(), None)
    end_session()
    drop_checkpoints()
    try:
        write_design_report(report, os.path.splitext(out_path)[0])
    except Exception:
        pass  # the report is a reading aid; the coverage file holds the same facts
    return report

# SPDX-License-Identifier: Apache-2.0
"""16 Dec: cosmetic features left out along the way (status "omitted") added later.

A fillet or chamfer SolidCraft's kernel could not build where Fusion has it was left out, so the
bodies' history stayed editable (f2s.pipeline._omit_cosmetic). After the last step each one is
tried again, first in its own place in the timeline (rolled back to it: the edge points are where
they were recorded, also for a design saved with its marker rolled back, and the order is
Fusion's), then at the end, in the ways the kernel allows:

1. as recorded (other features put back before it may have changed what stood in its way)
2. edge by edge over all its commands, keeping the edges that build, each failing edge once
   more with the largest size the kernel says fits

The omitted steps go in timeline order, each place moved on by what went in before it (a
chamfer's edge can lie on an earlier one). A try is kept when it builds, keeps every body, and
brings the bodies closer to Fusion's final volumes; bodies made from it later (a copy, a mirror)
may change with it, as they do in Fusion. As recorded and closing the gap, the step counts as
translated; anything else that helps is "approximated" and says how. What is still open stays
"omitted", with its tries, for the agentic pass.
"""

import copy
import re
import threading

from f2s.state import omit_extent, omit_extent_tol, omit_offset, vol_offset
from f2s.verify import cache
from f2s.verify.lockstep import lockstep

_FITS = re.compile(r"largest (?:distance|radius|size) that fits is ([\d.]+) mm")
_CLOSED_MM3 = 1e-3  # a gap this small is closed (measuring noise)
ADD_LATER_BUDGET_S = 180  # engine seconds per design for all tries
MAX_SINGLE_EDGES = 60  # edge by edge only up to this many edges per feature


def _size_key(c):
    p = c.get("params") or {}
    if c.get("command") == "solid.fillet" and "radius" in p:
        return "radius"
    if c.get("command") == "solid.chamfer" and "distance" in p and "distance2" not in p:
        return "distance"
    return None


def _smaller(c, err):
    """The command with the largest size the kernel's message says fits, or None."""
    m = _FITS.search(err or "")
    key = _size_key(c)
    if not m or not key:
        return None
    fits = float(m.group(1)) * 0.98  # just inside what fits
    if fits <= 1e-4:
        return None
    out = copy.deepcopy(c)
    out["params"][key] = f"{fits:.4g} mm"
    return out


def _edges_alone(c):
    edges = (c.get("params") or {}).get("edges") or []
    if c.get("command") not in ("solid.fillet", "solid.chamfer") or len(edges) < 2:
        return None
    return [dict(c, params=dict(c["params"], edges=[e])) for e in edges]


def _fit_bodies(cmds_in, names):
    """Commands whose `body` no longer exists lose it (the edge points still name the edges)."""
    out = []
    for c in cmds_in:
        c = copy.deepcopy(c)
        b = (c.get("params") or {}).get("body")
        if b is not None and b not in names:
            c["params"].pop("body", None)
        out.append(c)
    return out


def _fusion_volumes(ctx):
    """{rebuilt body: Fusion's volume} for the bodies paired one to one at the end."""
    fusion, names = ctx.get("fusion_bodies") or [], ctx.get("names")
    pairs = getattr(names, "pairs", None) or []
    out = {}
    for fb, pair in zip(fusion, pairs):
        if pair and len(pair) == 1 and fb.get("volume_mm3") is not None:
            out[pair[0]] = fb["volume_mm3"]
    return out


def add_omitted_later(cmds, steps, ctx, cli, only_in_place=False):
    """Try every omitted step again (`cmds` extended in place). only_in_place: not at the end
    (a design saved with its marker rolled back, where the end is past the marker).
    -> summary dict; "inserted" lists [timeline position, features] of what went in its place"""
    tid = threading.get_ident()
    off = omit_offset.setdefault(tid, {})
    voff = vol_offset.get(tid) or {}
    summary = {"tried": 0, "moved_to_end": 0, "approximated": 0, "still_open": 0, "inserted": []}
    if not cli or ctx.get("built") is None:
        return summary
    fv = _fusion_volumes(ctx)
    t0 = cache.clock()

    def deviation(vols):
        return sum(abs(vols[b] - voff.get(b, 0.0) - fv[b]) for b in fv if b in vols)

    todo = [r for r in steps if r.get("status") == "omitted"]
    todo.sort(key=lambda r: ((r.get("omitted") or {}).get("timeline_position") or 0, r.get("index") or 0))
    for rec in todo:
        info = rec.get("omitted") or {}
        base = info.get("commands") or []
        if not base:
            summary["still_open"] += 1
            continue
        if cache.clock() - t0 > ADD_LATER_BUDGET_S:
            summary["still_open"] += 1
            summary["out_of_time"] = True
            rec["added_later"] = {"result": "not tried: out of time"}
            continue
        summary["tried"] += 1
        vol = {b.get("name"): b.get("volume_mm3") or 0.0 for b in ctx["built"]}
        dev0 = deviation(vol)
        base = _fit_bodies(base, vol)
        tries = []

        def judge(trial):
            """-> ((bodies, volumes, deviation), None) when the trial builds, keeps every body
            and brings the bodies closer to Fusion's final volumes; else (None, why)"""
            got, err = lockstep(cli, cmds + trial)
            if err:
                return None, err
            now = {b.get("name"): b.get("volume_mm3") or 0.0 for b in got}
            if set(now) != set(vol):
                return None, "the bodies changed"
            dev = deviation(now)
            if dev >= dev0 - 1e-6:
                return None, "brings the volumes no closer to Fusion's"
            return (got, now, dev), None

        kept, how = None, None
        pos = info.get("timeline_position")
        places = []
        if isinstance(pos, int):
            # moved on by what went in before it (in timeline order, so an edge on an earlier
            # feature put back is there to pick)
            at = pos + sum(k for p, k in summary["inserted"] if p <= pos)
            places.append(
                (
                    "in its place",
                    lambda t, a=at: [{"command": "timeline.roll_to", "params": {"position": a}}]
                    + t
                    + [{"command": "timeline.roll_to_end", "params": {}}],
                )
            )
        if not only_in_place:
            places.append(("at the end", lambda t: t))
        for where, wrap in places:
            got = _ladder(base, wrap, judge, cmds, cli, tries, where)
            if got:
                kept, how = got
                break
        if kept is None:
            summary["still_open"] += 1
            rec["added_later"] = {"result": "still open", "tries": [[h, (e or "")[:200]] for h, e in tries]}
            continue
        trial, (got, now, dev) = kept
        if how.endswith("at the end") and cache.clock() - t0 <= ADD_LATER_BUDGET_S:
            extra, res = _followers(trial, cmds, cli, vol, now, fv, voff, dev)
            if extra:
                trial = trial + extra
                got, now, dev = res
                n = len({c["params"]["body"] for c in extra})
                how += f", also on {n} {'body' if n == 1 else 'bodies'} made from it later"
        cmds.extend(trial)
        if how.endswith("in its place"):
            summary["inserted"].append(
                [pos, sum(1 for c in trial if not c["command"].startswith("timeline."))]
            )
        # what still differs, for the later checks and the final comparison allowing for it
        changed = [b for b in now if abs(now[b] - vol.get(b, 0.0)) > 1e-9]
        for b in changed:
            left = now[b] - voff.get(b, 0.0) - fv[b] if b in fv else off.get(b, 0.0) + now[b] - vol[b]
            if abs(left) > 1e-9:
                off[b] = left
            else:
                off.pop(b, None)
                (omit_extent.get(tid) or {}).pop(b, None)  # the feature is in: its box is Fusion's
                (omit_extent_tol.get(tid) or {}).pop(b, None)
        ctx["built"] = got
        closed = all(abs(off.get(b, 0.0)) <= _CLOSED_MM3 for b in changed)
        rec["added_later"] = {
            "result": how,
            "commands": len(trial),
            "deviation_mm3_before": round(dev0, 4),
            "deviation_mm3_after": round(dev, 4),
            "bodies_changed": len(changed),
        }
        if how.startswith("as recorded") and closed:
            rec["status"] = "translated"
            rec["moved_to_end"] = how.endswith("at the end")
            summary["moved_to_end"] += 1
        else:
            rec["status"] = "approximated"
            summary["approximated"] += 1
    return summary


MAX_FOLLOWERS = 4  # other bodies tried per feature


def _followers(trial, cmds, cli, vol, now, fv, voff, dev):
    """19 Dec (Kabeldurchführung Fase4): a feature added at the end reaches only the body it was
    picked on. In Fusion it stood before a mirror or copy, so the bodies made from that body have
    it too. Every other body that still differs from Fusion and did not change with the feature
    gets the same commands named to it, edge by edge, each failing edge once more with the size
    the kernel says fits; kept when it brings the volumes closer to Fusion's.
    -> (extra commands, (bodies, volumes, deviation)) or ([], None)"""

    def deviation(vols):
        return sum(abs(vols[b] - voff.get(b, 0.0) - fv[b]) for b in fv if b in vols)

    feats = [c for c in trial if c["command"] in ("solid.fillet", "solid.chamfer")]
    if not feats:
        return [], None
    picked = {(c.get("params") or {}).get("body") for c in feats}
    cands = [
        b
        for b in fv
        if b in now
        and b not in picked
        and abs(now[b] - vol.get(b, 0.0)) <= 1e-9
        and abs(now[b] - voff.get(b, 0.0) - fv[b]) > _CLOSED_MM3
    ]
    extra, best = [], None
    for b in cands[:MAX_FOLLOWERS]:
        singles = []
        for c in feats:
            for s in _edges_alone(c) or [c]:
                singles.append(dict(s, params=dict(s["params"], body=b)))
        ok = []
        for c in singles:
            _got, e = lockstep(cli, cmds + trial + extra + ok + [c])
            if not e:
                ok.append(c)
                continue
            c2 = _smaller(c, e)
            if c2 is not None and not lockstep(cli, cmds + trial + extra + ok + [c2])[1]:
                ok.append(c2)
        if not ok:
            continue
        got, e = lockstep(cli, cmds + trial + extra + ok)
        if e:
            continue
        vols = {x.get("name"): x.get("volume_mm3") or 0.0 for x in got}
        d = deviation(vols)
        if set(vols) == set(now) and d < (best[2] if best else dev) - 1e-6:
            extra += ok
            best = (got, vols, d)
    return extra, best


def _ladder(base, wrap, judge, cmds, cli, tries, where):
    """As recorded, then edge by edge over all commands, each wrapped by `wrap` (in its place
    or at the end). -> ((commands to add, judged result), how) or None"""
    res, err = judge(wrap(base))
    tries.append((f"as recorded, {where}", err))
    if res:
        return (wrap(base), res), f"as recorded, {where}"
    hint = err if len(base) == 1 else None  # a size hint is only sure for a one-command feature
    singles = []
    for c in base:
        singles.extend(_edges_alone(c) or [c])
    if len(singles) > MAX_SINGLE_EDGES:
        tries.append((f"edge by edge, {where}", f"not tried: {len(singles)} edges"))
        return None
    if len(singles) == 1 and _smaller(singles[0], err) is None:
        return None  # nothing else to try for one edge
    ok_cmds, smaller_used = [], False
    for c in singles:
        _got, e = lockstep(cli, cmds + wrap(ok_cmds + [c]))
        if not e:
            ok_cmds.append(c)
            continue
        c2 = _smaller(c, e) or _smaller(c, hint)
        if c2 is not None:
            _got, e = lockstep(cli, cmds + wrap(ok_cmds + [c2]))
            if not e:
                ok_cmds.append(c2)
                smaller_used = True
    if not ok_cmds:
        tries.append((f"edge by edge, {where}", "no edge builds"))
        return None
    res, err = judge(wrap(ok_cmds))
    tries.append((f"edge by edge, {where}", err))
    if not res:
        return None
    all_same = len(ok_cmds) == len(singles) and not smaller_used
    label = (
        "as recorded, edge by edge"
        if all_same
        else "edge by edge ({} of {} edges{})".format(
            len(ok_cmds), len(singles), ", some smaller" if smaller_used else ""
        )
    )
    return (wrap(ok_cmds), res), f"{label}, {where}"

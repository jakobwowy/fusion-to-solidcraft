# SPDX-License-Identifier: Apache-2.0
"""16 Dec: cosmetic features left out along the way (status "omitted") added at the end.

A fillet or chamfer SolidCraft's kernel could not build where Fusion has it was left out, so the
bodies' history stayed editable (f2s.pipeline._omit_cosmetic). After the last step each one is
tried again at the end of the timeline, where cosmetic edges belong anyway, in the ways the
kernel allows, first to last:

1. as recorded (later steps may have changed what stood in its way)
2. edge by edge, keeping the edges that build, each failing edge once more with the largest size
   the kernel says fits
3. the whole feature with the largest size the kernel says fits

A try is kept only when it builds, changes no body but the ones the feature changed in Fusion,
and makes the gap to Fusion's volume smaller (omit_offset). As recorded and closing the gap, the
step counts as translated (moved to the end); anything else that helps is "approximated" and
says how. What is still open stays "omitted" for the agentic pass.
"""

import copy
import re
import threading

from f2s.state import omit_offset
from f2s.verify.lockstep import lockstep

_FITS = re.compile(r"largest (?:distance|radius|size) that fits is ([\d.]+) mm")
_CLOSED_MM3 = 1e-3  # a gap this small is closed (measuring noise)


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


def add_omitted_later(cmds, steps, ctx, cli):
    """Try every omitted step again at the end of `cmds` (extended in place). -> summary dict"""
    off = omit_offset.setdefault(threading.get_ident(), {})
    summary = {"tried": 0, "moved_to_end": 0, "approximated": 0, "still_open": 0}
    if not cli or ctx.get("built") is None:
        return summary
    for rec in steps:
        if rec.get("status") != "omitted":
            continue
        info = rec.get("omitted") or {}
        base = info.get("commands") or []
        if not base:
            summary["still_open"] += 1
            continue
        summary["tried"] += 1
        built = ctx["built"]
        vol = {b.get("name"): b.get("volume_mm3") or 0.0 for b in built}
        mine = {b.get("rebuilt") for b in info.get("bodies") or [] if b.get("rebuilt") in vol}
        if not mine:
            summary["still_open"] += 1
            rec["added_later"] = {"result": "its bodies are no longer in the rebuild"}
            continue
        gap0 = sum(abs(off.get(r, 0.0)) for r in mine)
        base = _fit_bodies(base, vol)
        tries = []

        def judge(trial):
            """-> (bodies, new offsets, gap) when the trial builds, touches only its bodies and helps"""
            got, err = lockstep(cli, cmds + trial)
            if err:
                return None, err
            now = {b.get("name"): b.get("volume_mm3") or 0.0 for b in got}
            if set(now) != set(vol):
                return None, "the bodies changed"
            for n, v in now.items():
                if n not in mine and abs(v - vol[n]) > 1e-6 * max(1.0, abs(vol[n])):
                    return None, f"body {n} changed too"
            new_off = {r: off.get(r, 0.0) + (now[r] - vol[r]) for r in mine}
            gap = sum(abs(v) for v in new_off.values())
            if gap >= gap0 - 1e-9:
                return None, "brings the volume no closer to Fusion's"
            return (got, new_off, gap), None

        kept, how = None, None
        # 1. as recorded, at the end
        res, err = judge(base)
        tries.append(("as recorded", err))
        if res:
            kept, how = (base, res), "as recorded"
        hint_err = err
        # 2. edge by edge (each failing edge once more with the size that fits)
        if kept is None and len(base) == 1 and _edges_alone(base[0]):
            ok_cmds, partial, smaller_used = [], None, False
            for c in _edges_alone(base[0]):
                got, e = lockstep(cli, cmds + ok_cmds + [c])
                if e:
                    c2 = _smaller(c, e) or _smaller(c, hint_err)
                    if c2 is not None:
                        got, e = lockstep(cli, cmds + ok_cmds + [c2])
                        if not e:
                            ok_cmds.append(c2)
                            smaller_used = True
                    continue
                ok_cmds.append(c)
            if ok_cmds:
                partial, err = judge(ok_cmds)
                tries.append(("edge by edge", err))
                if partial:
                    n_all = len(base[0]["params"]["edges"])
                    kept = (ok_cmds, partial)
                    how = "edge by edge ({} of {} edges{})".format(
                        len(ok_cmds), n_all, ", some smaller" if smaller_used else ""
                    )
        # 3. the whole feature with the size that fits
        if kept is None and len(base) == 1:
            c2 = _smaller(base[0], hint_err)
            if c2 is not None:
                res, err = judge([c2])
                tries.append(("smaller size", err))
                if res:
                    kept, how = (
                        ([c2], res),
                        "smaller size ({} instead of {})".format(
                            c2["params"][_size_key(c2)], base[0]["params"][_size_key(base[0])]
                        ),
                    )
        if kept is None:
            summary["still_open"] += 1
            rec["added_later"] = {"result": "still open", "tries": [[h, (e or "")[:200]] for h, e in tries]}
            continue
        trial, (got, new_off, gap) = kept
        cmds.extend(trial)
        ctx["built"] = got
        off.update(new_off)
        closed = gap <= _CLOSED_MM3 * max(1, len(mine))
        rec["added_later"] = {
            "result": how,
            "commands": len(trial),
            "gap_mm3_before": round(gap0, 4),
            "gap_mm3_after": round(gap, 4),
        }
        if how == "as recorded" and closed:
            rec["status"] = "translated"
            rec["moved_to_end"] = True
            summary["moved_to_end"] += 1
        else:
            rec["status"] = "approximated"
            summary["approximated"] += 1
    return summary

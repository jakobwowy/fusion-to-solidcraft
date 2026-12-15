# SPDX-License-Identifier: Apache-2.0
"""Building the script so far and measuring it (the step-by-step check)."""

import threading

from f2s import config
from f2s.config import LOCKSTEP_FAST_BODIES, LOCKSTEP_SNAPS, USE_SESSION
from f2s.state import lockstep_snaps, lockstep_stats, lockstep_timeline
from f2s.verify import cache
from f2s.verify.session import _cli_json, _lockstep_session, checkpoints, eval_from


def _snap(cmds, bodies, feats):
    snaps = lockstep_snaps.setdefault(threading.get_ident(), [])
    snaps.append((list(cmds), bodies, feats))
    del snaps[:-LOCKSTEP_SNAPS]


def _lockstep_fast(cli, cmds, snap):
    """Crosslink 2026-11-16: the check for a big assembly.

    Measuring is what a check costs: SolidCraft's eval takes the mass properties of every body,
    47 s on all cores for the 2,400 bodies of a motherboard, at every step (one assembly: 85 min
    for 55 steps). A step changes a handful of them. So from LOCKSTEP_FAST_BODIES bodies on, the
    script is run with two read-only commands at its end (the body names, and for each body the
    features that made or changed it), the engine's own word on what each new command created
    or changed is taken from its results, and only those bodies are measured in a second run.
    Every other body keeps the measurement of the last build this script is a continuation of.
    -> (bodies, None), (None, error), or None when the full check has to do it
    """
    old_cmds, old_bodies, old_feats = snap
    n = len(old_cmds)
    if any(c.get("command", "").startswith("component.") for c in cmds[n:]):
        return None  # a body in another component: names and places may differ
    res, err = _cli_json(
        cli,
        ["run", "--results"],
        cmds
        + [
            {"command": "document.inspect", "params": {"bodies": "names"}},
            {"command": "model.body_features", "params": {}},
        ],
    )
    if err:
        return None, err
    if not isinstance(res, list) or len(res) != len(cmds) + 2:
        return None
    doc, bf = res[-2] or {}, res[-1] or {}
    names = doc.get("bodies")
    if not isinstance(names, list) or len(set(names)) != len(names):
        return None
    feats = {b.get("body"): [f.get("id") for f in b.get("features") or []] for b in bf.get("bodies") or []}
    have = {b.get("name"): b for b in old_bodies}
    need = set()
    for r in res[n : len(cmds)]:
        if isinstance(r, dict):
            need.update(r.get("created_bodies") or [])
            need.update(r.get("changed_bodies") or [])
    for nm in names:
        if nm not in have or (old_feats is not None and feats.get(nm) != old_feats.get(nm)):
            need.add(nm)
    need = [nm for nm in names if nm in need]
    if len(need) * 2 > len(names):
        return None
    got = {}
    if need:
        res2, err2 = _cli_json(
            cli, ["run", "--results"], cmds + [{"command": "inspect.measure", "params": {"bodies": need}}]
        )
        if err2 or not isinstance(res2, list) or not res2:
            return None
        got = {b.get("name"): b for b in (res2[-1] or {}).get("bodies") or []}
        if any(nm not in got for nm in need):
            return None
    bodies = [got.get(nm) or have[nm] for nm in names]
    lockstep_timeline[threading.get_ident()] = doc.get("timeline") or []
    _snap(cmds, bodies, feats)
    st = lockstep_stats.setdefault(threading.get_ident(), {})
    st["fast"] = st.get("fast", 0) + 1
    st["measured"] = st.get("measured", 0) + len(need)
    return [b for b in bodies if b.get("measured_by") != "mesh"], None


def lockstep(cli, cmds):
    """Build the script so far. -> (bodies, None) or (None, error)

    The answer for these exact commands may come from the disk cache (f2s.verify.cache); the
    open session then simply catches up at the next build it really has to do.
    """
    tid = threading.get_ident()

    def compute():
        bodies, err = _lockstep_engine(cli, cmds)
        return {"bodies": bodies, "err": err, "timeline": lockstep_timeline.get(tid) if err is None else None}

    before = dict(lockstep_stats.get(tid) or {})
    got = cache.call(
        "lockstep", cli, cmds, compute, keep=lambda v: v["bodies"] is not None or cache.keepable(v["err"])
    )
    if got["err"] is None:
        lockstep_timeline[tid] = got.get("timeline") or []
    if (lockstep_stats.get(tid) or {}) == before:  # nothing ran: the answer came from the cache
        st = lockstep_stats.setdefault(tid, {})
        st["cached"] = st.get("cached", 0) + 1
    return got["bodies"], got["err"]


def _lockstep_engine(cli, cmds):
    if USE_SESSION:
        got = _lockstep_session(cli, cmds)
        if got is not None:
            return got
        # 15 Dec: the session could not do it; build only what follows its last saved state
        best = None if config.FULL_ON_REFUSAL else checkpoints().find(cmds)
        if best and best[0] > 0:
            res, err = eval_from(cli, cmds, *best)
            st = lockstep_stats.setdefault(threading.get_ident(), {})
            st["from_checkpoint"] = st.get("from_checkpoint", 0) + 1
            if err:
                return None, err
            lockstep_timeline[threading.get_ident()] = res.get("timeline") or []
            return [b for b in res.get("bodies") or [] if b.get("measured_by") != "mesh"], None
    snaps = lockstep_snaps.get(threading.get_ident()) or []
    snap = next((s for s in reversed(snaps) if len(s[0]) <= len(cmds) and cmds[: len(s[0])] == s[0]), None)
    if snap and len(snap[1]) >= LOCKSTEP_FAST_BODIES:
        fast = _lockstep_fast(cli, cmds, snap)
        if fast is not None:
            return fast
    res, err = _cli_json(cli, ["eval"], cmds)
    if err:
        return None, err
    if not isinstance(res, dict):
        return None, "no output"
    lockstep_timeline[threading.get_ident()] = res.get("timeline") or []
    bodies = res.get("bodies") or []
    if len(bodies) >= LOCKSTEP_FAST_BODIES:
        _snap(cmds, bodies, None)
    st = lockstep_stats.setdefault(threading.get_ident(), {})
    st["full"] = st.get("full", 0) + 1
    # An inserted mesh is listed among the bodies; Fusion's body lists hold solids only.
    return [b for b in bodies if b.get("measured_by") != "mesh"], None

# SPDX-License-Identifier: Apache-2.0
"""Twins: a component placed more than once (16 Dec).

Fusion keeps one definition per component; a feature in it changes every placement at once.
The rebuild builds features in the design's own space, so a feature reaches one body only
(f2s.translate.extrude._targets twins="one", edges._only_body). After the step, every twin
Fusion shows changed is copied from the one that got the feature, moved by the motion between
the two placements; the twin it replaces is removed. A copy in SolidCraft follows its source,
as a placement follows its component in Fusion.

MFT-Table-SchulladenFrontenGriffFrässung: Bohrvorlage sits in both placements of
"Schubladengriff Ausgefräst (1)"; its extrudes and chamfer reached one of them.
"""

from f2s.translate.joint import motion
from f2s.translate.structure import _IDENTITY, _moved_box


def _close(a, b, tol=1e-2):
    return all(abs(u - v) < tol for qa, qb in zip(a, b) for u, v in zip(qa, qb))


def _motions(comp, ctx):
    """The identity and every motion between two recorded placements of `comp` (rows, mm)."""
    out = [[_IDENTITY[0:4], _IDENTITY[4:8], _IDENTITY[8:12], _IDENTITY[12:16]]]
    mats = [m for c, m in (ctx.get("placements") or {}).values() if c == comp and isinstance(m, list)]
    for a in mats:
        for b in mats:
            if a is not b:
                out.append(motion(a, b))
    return out


def twin_copies(step, fusion, built, names, ctx):
    """[(stale rebuilt bodies, source rebuilt body, 12-value matrix)] for the twins this step
    left behind, or [] when there are none or one cannot be placed.

    fusion: Fusion's solid bodies after the step; names: their pairing with `built` (pairs per
    index). ctx["fusion_bodies"] and ctx["names"] still hold the pairing before the step.
    """
    pairs = getattr(names, "pairs", None)
    if pairs is None or len(pairs) != len(fusion):
        return []
    used = {b for p in pairs if p for b in p}
    prev, prev_names = ctx.get("fusion_bodies") or [], ctx.get("names")
    prev_pairs = getattr(prev_names, "pairs", None)
    if prev_pairs is not None and len(prev_pairs) != len(prev):
        prev_pairs = None
    built_names = {b.get("name") for b in built}
    out, taken = [], set()
    for fb in (step.get("x") or {}).get("bodies") or []:
        key = (fb.get("name"), fb.get("component"))
        same = [i for i, b in enumerate(fusion) if (b.get("name"), b.get("component")) == key]
        if len(same) < 2:
            continue
        good = [i for i in same if pairs[i] and len(pairs[i]) == 1]
        left = [i for i in same if not pairs[i]]
        if not good or not left:
            continue
        src = good[0]
        # the twins' old bodies: paired with this body's twins before the step, unpaired now
        stale = []
        if prev_pairs is not None:
            for j, b in enumerate(prev):
                if (b.get("name"), b.get("component")) == key and prev_pairs[j]:
                    stale += [
                        n for n in prev_pairs[j] if n not in used and n in built_names and n not in taken
                    ]
        for u in left:
            m = next(
                (
                    m
                    for m in _motions(key[1], ctx)
                    if fusion[src].get("bbox_mm")
                    and fusion[u].get("bbox_mm")
                    and _close(_moved_box(fusion[src]["bbox_mm"], m), fusion[u]["bbox_mm"])
                ),
                None,
            )
            if m is None:
                return []
            mine = stale[:1]
            stale = stale[1:]
            taken.update(mine)
            out.append(
                (mine, pairs[src][0], [round(v, 12) for row in m[:3] for v in row] + [0.0, 0.0, 0.0, 1.0])
            )
    return out


def twin_commands(copies, at=None):
    """The script lines for twin_copies' answer. `at` (the step number) keeps the removed
    bodies' names apart: 18 Dec (MFT-Table-SchulladenFrontenGriffFrässung), a second step with
    twins named its stale one "stale twin #0" again, which an earlier removal still held."""
    from f2s.remove import remove_commands

    why = "stale twin" if at is None else "stale twin at step {}".format(at)
    cmds = remove_commands(sorted({n for s, _, _ in copies for n in s}), why)
    for _, src, mat in copies:
        cmds.append({"command": "solid.move", "params": {"bodies": [src], "copy": True, "matrix": mat}})
    return cmds

# SPDX-License-Identifier: Apache-2.0
"""Pairing Fusion's bodies with the rebuilt ones, and explaining mismatches."""

import re
import threading

from f2s.config import ARTEFACT_BODY_MM3, BODY_VOLUME_FLOOR_MM3, IMPORT_VOLUME_TOL, SURFACE_TOL_MM
from f2s.state import import_lost, omit_extent, omit_extent_tol, omit_offset, vol_offset
from f2s.verify.session import _cli_json


class Names(dict):
    """Fusion body name -> rebuilt body name. `matched` counts paired Fusion bodies, which is
    more than the entries when Fusion has two bodies of one name in one component (a split
    leaves "Body1" and "Body1"); the name then stands for the one paired last."""

    matched = 0
    pairs = None  # per Fusion body, in list order: the rebuilt bodies paired with it, or None
    artefacts = ()  # Fusion bodies left unpaired because they are too small to be real


_strict = threading.local()


class strict:
    """Within it, bodies are compared without allowing for features left out (omit_offset)."""

    def __enter__(self):
        _strict.on = True

    def __exit__(self, *exc):
        _strict.on = False



OMIT_DRIFT = 0.03  # how far a body with a left-out cosmetic feature may drift in volume

def _sv(sb):
    """A rebuilt body's volume, less the measuring difference noted when it came from Fusion
    and (outside `strict`) less what a left-out cosmetic feature would have changed."""
    v = sb.get("volume_mm3")
    if v is None:
        return None
    tid = threading.get_ident()
    v -= (vol_offset.get(tid) or {}).get(sb.get("name"), 0.0)
    if not getattr(_strict, "on", False):
        v -= (omit_offset.get(tid) or {}).get(sb.get("name"), 0.0)
    return v


def _sbox(sb):
    """A rebuilt body's box (min, max), moved (outside `strict`) as a left-out cosmetic feature
    moved Fusion's box (omit_extent). -> (None, None) without a box"""
    sbb = sb.get("bbox") or {}
    lo, hi = sbb.get("min"), sbb.get("max")
    if not lo or not hi:
        return None, None
    if not getattr(_strict, "on", False):
        d = (omit_extent.get(threading.get_ident()) or {}).get(sb.get("name"))
        if d:
            lo = [lo[k] + d[0][k] for k in range(3)]
            hi = [hi[k] + d[1][k] for k in range(3)]
    return lo, hi


def _stol(sb):
    """How far (mm) a rebuilt body's box may be off in any direction, outside `strict`, for a
    left-out feature its copy lacks (omit_extent_tol)."""
    if getattr(_strict, "on", False):
        return 0.0
    return (omit_extent_tol.get(threading.get_ident()) or {}).get(sb.get("name"), 0.0)


def match_bodies(fusion, built, fresh=(), prev=None):
    """Pair Fusion's bodies with the rebuild's by extent and volume. -> ({fusion: built}, ok)

    fresh: names of rebuilt bodies that just came in from Fusion's state file (looser volume).
    prev: the pairing after the step before ({fusion name: rebuilt name}); among bodies within
    the limits the earlier partner wins (19 Dec, Kabeldurchführung Verschieben2: a copy turned
    onto its original, two alike bodies in one place swapped names, and the next move turned
    the original instead of the copy). Only for names Fusion gives one body."""
    names, used = Names(), set()
    if not any(fb.get("solid") is False for fb in fusion):
        # 19 Dec (MFT-CNC_CNC-Steuerung, the linked BTT HDMI5 with three sheets): the steps compare
        # Fusion's solids only, so the rebuild's open bodies (closed false, no volume) are left
        # out as well; they come with the design they belong to and are compared where it is.
        built = [sb for sb in built if not (sb.get("closed") is False and sb.get("volume_mm3") is None)]
    counts = {}
    for fb in fusion:
        counts[fb.get("name")] = counts.get(fb.get("name"), 0) + 1
    names.pairs = [None] * len(fusion)
    for fi, fb in enumerate(fusion):
        bb, vol = fb.get("bbox_mm"), fb.get("volume_mm3")
        if not bb:
            continue
        size = max(max(bb[1][k] - bb[0][k] for k in range(3)), 1e-6)
        best, best_d = None, None
        for sb in built:
            if sb.get("name") in used:
                continue
            smin, smax = _sbox(sb)
            if not smin:
                continue
            d = max(max(abs(smin[k] - bb[0][k]), abs(smax[k] - bb[1][k])) for k in range(3))
            d = max(0.0, d - _stol(sb))
            sv = _sv(sb)
            if d > 1e-3 * size + 1e-3:
                continue
            # 19 Nov: the two kernels do not measure every body alike (an imported
            # extruder part: 0.37 % apart; a turntable and an extrusion mount: 0.21 %). With the
            # same extent and the same number of faces half a percent is allowed; a missing
            # hole or fillet changes the face count and keeps the strict limit.
            vtol = 5e-3 if fb.get("faces") and fb.get("faces") == sb.get("faces") else 2e-3
            if sb.get("name") in fresh:
                vtol = max(vtol, IMPORT_VOLUME_TOL)
            # 16 Dec (VisionPlates: a digit 0.2 mm thick, 0.022 mm3 = 0.8 % off from the spline fit
            # of its outline): for a thin body a percentage is the wrong measure; 1 um over its
            # surface is allowed as well (far below 0.2 % for any body of some thickness)
            floor = max(BODY_VOLUME_FLOOR_MM3, SURFACE_TOL_MM * (fb.get("area_mm2") or 0.0))
            if vol and sv is not None and abs(sv - vol) > max(vtol * abs(vol), floor):
                continue
            # 16 Dec (MFT-Table: two drawer fronts in one place, 0.39 % apart in volume): the
            # first body within the limits took the other's partner, and a later chamfer named
            # the wrong body. Extent and volume both count, each against its own limit.
            score = d / (1e-3 * size + 1e-3)
            if vol and sv is not None:
                score += abs(sv - vol) / max(vtol * abs(vol), floor)
            if prev and counts.get(fb.get("name")) == 1 and prev.get(fb.get("name")) == sb.get("name"):
                score -= 2.0
            if best_d is None or score < best_d:
                best, best_d = sb.get("name"), score
        if best:
            names[fb.get("name")] = best
            names.matched += 1
            names.pairs[fi] = [best]
            used.add(best)
    # Crosslink 2026-11-16: Fusion's box of a body inside a rotated component is the box of the
    # turned local box, so it is too large (a fan turned 45 degrees reads 162 mm wide instead
    # of 115). Such a body is paired by volume and centre of mass, with the rebuilt body's
    # extent lying inside Fusion's.
    for fi, fb in enumerate(fusion):
        if names.pairs[fi] is not None:
            continue
        bb, vol, com = fb.get("bbox_mm"), fb.get("volume_mm3"), fb.get("center_of_mass")
        if not bb or not vol or not com:
            continue
        size = max(max(bb[1][k] - bb[0][k] for k in range(3)), 1e-6)
        tol = 1e-3 * size + 1e-2
        best, best_d = None, None
        for sb in built:
            (smin, smax), sc, sv = _sbox(sb), sb.get("center_of_mass"), _sv(sb)
            if sb.get("name") in used or not smin or not sc or sv is None:
                continue
            vt = IMPORT_VOLUME_TOL if sb.get("name") in fresh else 2e-3
            if abs(sv - vol) > max(vt * abs(vol), BODY_VOLUME_FLOOR_MM3):
                continue
            t2 = tol + _stol(sb)
            if not all(smin[k] >= bb[0][k] - t2 and smax[k] <= bb[1][k] + t2 for k in range(3)):
                continue
            d = max(abs(sc[k] - com[k]) for k in range(3))
            # 19 Nov: Fusion's centre of mass is not exact (a lead screw nut turned 45
            # degrees: 0.21 mm off on a 31 mm box, volume equal to 0.004 %). Volume and extent
            # are already checked above, so one percent of the size is allowed here.
            if d <= max(tol, 1e-2 * size) and (best_d is None or d < best_d):
                best, best_d = sb.get("name"), d
        if best:
            names[fb.get("name")] = best
            names.matched += 1
            names.pairs[fi] = [best]
            used.add(best)
    # 21 Dec (KehrAbsaugung Schale2): a cosmetic chamfer left out before a shell changes the
    # body by another amount after the shell (-0.6 % before, +1.7 % after), so the offset noted
    # for it no longer fits and the housing never paired again: a join without targets then
    # merged a strip into it. A body with a left-out feature, of Fusion's extent, within
    # OMIT_DRIFT of its volume and the only such candidate, is paired, and its offset follows.
    if not getattr(_strict, "on", False):
        offs = omit_offset.setdefault(threading.get_ident(), {})
        for fi, fb in enumerate(fusion):
            if names.pairs[fi] is not None:
                continue
            bb, vol = fb.get("bbox_mm"), fb.get("volume_mm3")
            if not bb or not vol:
                continue
            size = max(max(bb[1][k] - bb[0][k] for k in range(3)), 1e-6)
            cands = []
            for sb in built:
                if sb.get("name") in used or sb.get("name") not in offs:
                    continue
                smin, smax = _sbox(sb)
                sv = _sv(sb)
                if not smin or sv is None:
                    continue
                d = max(max(abs(smin[k] - bb[0][k]), abs(smax[k] - bb[1][k])) for k in range(3))
                if d - _stol(sb) <= 1e-3 * size + 1e-3 and abs(sv - vol) <= OMIT_DRIFT * abs(vol):
                    cands.append((sb.get("name"), sv))
            if len(cands) == 1:
                nm, sv = cands[0]
                offs[nm] = offs.get(nm, 0.0) + (sv - vol)
                names[fb.get("name")] = nm
                names.matched += 1
                names.pairs[fi] = [nm]
                used.add(nm)
    # Crosslink 2026-11-15: one Fusion body can be several separate lumps (an imported QR code
    # is 68 modules in one body). A STEP import brings each lump in as a body of its own, so a
    # Fusion body left without a partner may be a group of rebuilt bodies: those inside its
    # extent whose volumes add up to its volume.
    groups = {}
    if names.matched < len(names):
        names.matched = len(names)
    for fi, fb in enumerate(fusion):
        if names.pairs[fi] is not None:
            continue
        bb, vol = fb.get("bbox_mm"), fb.get("volume_mm3")
        if not bb or not vol:
            continue
        size = max(max(bb[1][k] - bb[0][k] for k in range(3)), 1e-6)
        tol = 1e-3 * size + 1e-3
        inside = []
        for sb in built:
            sbb = sb.get("bbox") or {}
            if sb.get("name") in used or not sbb.get("min"):
                continue
            if all(sbb["min"][k] >= bb[0][k] - tol and sbb["max"][k] <= bb[1][k] + tol for k in range(3)):
                inside.append(sb)
        if len(inside) < 2:
            continue

        def whole(group):
            total = sum(sb.get("volume_mm3") or 0 for sb in group)
            lo = [min(sb["bbox"]["min"][k] for sb in group) for k in range(3)]
            hi = [max(sb["bbox"]["max"][k] for sb in group) for k in range(3)]
            return all(
                abs(lo[k] - bb[0][k]) <= tol and abs(hi[k] - bb[1][k]) <= tol for k in range(3)
            ) and abs(total - vol) <= max(2e-3 * abs(vol), BODY_VOLUME_FLOOR_MM3)

        fits = whole(inside)
        if not fits and len(inside) <= 12:
            # Crosslink 2026-11-16: lumps of a neighbouring body can lie inside this body's
            # extent as well (two mirrored halves overlap); look for the lumps that make it up.
            import itertools

            for n in range(len(inside) - 1, 1, -1):
                hit = next((g for g in itertools.combinations(inside, n) if whole(g)), None)
                if hit:
                    inside, fits = list(hit), True
                    break
        if fits:
            members = [sb.get("name") for sb in inside]
            names[fb.get("name")] = members[0]
            names.matched += 1
            names.pairs[fi] = members
            groups[fb.get("name")] = members
            used.update(members)
    # 15 Dec: a body of a few thousandths of a mm3 is an artefact of Fusion's sketch, not part of
    # the design; a rebuild without it is the same part (see ARTEFACT_BODY_MM3).
    art = [
        fb.get("name")
        for fi, fb in enumerate(fusion)
        if names.pairs[fi] is None
        and fb.get("solid") is not False
        and isinstance(fb.get("volume_mm3"), (int, float))
        and 0 < fb["volume_mm3"] < ARTEFACT_BODY_MM3
    ]
    if art:
        names.artefacts = art
        names.matched += len(art)
    ok = names.matched == len(fusion) and len(used) == len(built)
    return names, ok, groups


def explain_mismatch(fusion, built, names, groups):
    """Why the bodies do not pair up, in a few words per body (for the coverage report)."""
    # Crosslink 2026-11-16: by `pairs`, not by name: an imported assembly has "Body1" in every
    # component, and counting names made 130 paired bodies of a board look unpaired.
    pairs = getattr(names, "pairs", None) or [None] * len(fusion)
    used = {b for pr in pairs if pr for b in pr}
    left = [b for b in built if b.get("name") not in used and (b.get("bbox") or {}).get("min")]
    out = []
    art = set(getattr(names, "artefacts", ()) or ())
    for fi, fb in enumerate(fusion):
        if pairs[fi] or not fb.get("bbox_mm") or fb.get("name") in art:
            continue
        if fb.get("solid") is False and not left:
            out.append(
                "{} ({}): surface body, not in what the STEP import brought in".format(
                    fb.get("name"), fb.get("component")
                )
            )
            if len(out) >= 3:
                break
            continue
        bb, vol = fb["bbox_mm"], fb.get("volume_mm3") or 0.0
        best = None
        for sb in left:
            d = max(
                max(abs(sb["bbox"]["min"][k] - bb[0][k]), abs(sb["bbox"]["max"][k] - bb[1][k]))
                for k in range(3)
            )
            if best is None or d < best[0]:
                best = (d, sb)
        if best is None:
            out.append("{}: no rebuilt body left for it".format(fb.get("name")))
        else:
            sv = best[1].get("volume_mm3") or 0.0
            out.append(
                "{}: nearest is {}, extent off by {:.3f} mm, volume {:.3f} vs {:.3f} mm3 ({:+.2f} %)".format(
                    fb.get("name"),
                    best[1].get("name"),
                    best[0],
                    sv,
                    vol,
                    (sv - vol) / vol * 100.0 if vol else 0.0,
                )
            )
        if len(out) >= 3:
            break
    extra = len(built) - len(used)
    if extra > 0 and len(out) < 3:
        out.append(f"{extra} rebuilt bodies have no Fusion partner")
    return out


def _sig(b):
    return (
        b.get("faces"),
        round(b.get("volume_mm3") or 0.0, 4),
        round(b.get("area_mm2") or 0.0, 4),
        tuple(round(v, 5) for c in (b.get("bbox_mm") or []) for v in c),
    )


_IMPORT_LOSS = re.compile(r"^solid '(.*)': (?:not imported|left out):")


def _import_losses(cli, cmds):
    """Names of the solids SolidCraft leaves out when it inserts these files. -> set or None"""
    res, err = _cli_json(cli, ["run", "--results", "--allow-errors"], cmds)
    if err or not isinstance(res, list):
        return None
    lost = set()
    for r in res:
        if not isinstance(r, dict):
            continue
        for w in r.get("warnings") or []:
            m = _IMPORT_LOSS.match(w if isinstance(w, str) else "")
            if m:
                lost.add(m.group(1))
    return lost


def _without_lost(bodies):
    """Fusion's bodies less those SolidCraft could not import earlier (one per entry)."""
    lost = list(import_lost.get(threading.get_ident()) or [])
    if not lost or not isinstance(bodies, list):
        return bodies
    out = []
    for b in bodies:
        key = (b.get("name"), _sig(b))
        if key in lost:
            lost.remove(key)
        else:
            out.append(b)
    return out

# SPDX-License-Identifier: Apache-2.0
"""Joints: where Fusion put the placements, not the joint itself.

A joint in Fusion moves a placement (and everything in it) until the two joint origins meet.
Recomputing that from the joint's definition (origins, flip, angle, offset, which side is
grounded, joints that build on each other) is easy to get wrong. Schema 30 records the result
instead: each placement a step moved, before and after. The rebuild moves the same bodies by the
same rigid motion; the step check then compares every body with Fusion's.

What SolidCraft gets is the position, not a joint: changing the parts later does not drag the
placement along. A linked design, inserted as a real placement (component.insert_design), is set
to Fusion's new placement directly.
"""

from f2s.errors import Skip
from f2s.translate.context import rebuilt_of

JOINT_KINDS = ("Joint", "AsBuiltJoint", "RigidGroup", "MotionLink")


def _mat(m):
    """Fusion's row-major 4x4 (translation in cm) -> rows in mm."""
    return [
        [m[0], m[1], m[2], m[3] * 10.0],
        [m[4], m[5], m[6], m[7] * 10.0],
        [m[8], m[9], m[10], m[11] * 10.0],
        [0.0, 0.0, 0.0, 1.0],
    ]


def _rigid_inverse(a):
    r = [[a[j][i] for j in range(3)] for i in range(3)]  # transpose of the rotation
    t = [-sum(r[i][k] * a[k][3] for k in range(3)) for i in range(3)]
    return [r[0] + [t[0]], r[1] + [t[1]], r[2] + [t[2]], [0.0, 0.0, 0.0, 1.0]]


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def motion(before, after):
    """The rigid motion that takes a placement from `before` to `after` (Fusion matrices), as
    world rows in mm: world points of its bodies move by after * before^-1."""
    return _mul(_mat(after), _rigid_inverse(_mat(before)))


def _stayed(fusion, after):
    """Indices of the bodies in `fusion` that Fusion still shows in the same place after the
    step. Matched as a multiset of (name, box): every placement of a component has
    bodies of the same names (SchubladenschrankHochEinReihig: two Links#), so a lookup by name
    took the moved twin's box for the one that stayed. Without a record, nothing stayed."""
    import collections

    def key(b):
        bb = b.get("bbox_mm")
        if not bb:
            return None
        return (b.get("name"), tuple(round(v, 3) for q in bb for v in q))

    left = collections.Counter(key(b) for b in after or [] if isinstance(b, dict) and key(b))
    out = set()
    for i, b in enumerate(fusion):
        k = key(b)
        if k and left[k] > 0:
            left[k] -= 1
            out.add(i)
    return out


def _fits(body, m, after):
    """How far the motion m puts this body's box from the nearest new box of its name (mm)."""
    from f2s.translate.structure import _moved_box

    if not body.get("bbox_mm"):
        return float("inf")
    q = _moved_box(body["bbox_mm"], m)
    best = float("inf")
    for a in after:
        if a.get("name") == body.get("name") and a.get("bbox_mm"):
            best = min(best, max(abs(u - v) for qa, qb in zip(q, a["bbox_mm"]) for u, v in zip(qa, qb)))
    return best


def _claims(moved, fusion, stayed, after, linked):
    """{body index: the one move it belongs to} for bodies several moves of the step could take.

    SchubladenschrankHochEinReihig's Starr 3 moves three placements of one component at once;
    each moved body went along with all three motions. A body belongs to the motion that puts
    its old box onto one of Fusion's new boxes of its name."""
    want = {}
    for n, mv in enumerate(moved):
        if linked.get(mv.get("full_path")) or not (
            isinstance(mv.get("before"), list) and isinstance(mv.get("after"), list)
        ):
            continue
        comps = {mv.get("component")} | set(mv.get("inside") or [])
        for i, b in enumerate(fusion):
            if b.get("component") in comps and i not in stayed:
                want.setdefault(i, []).append(n)
    out = {}
    for i, ns in want.items():
        if len(ns) < 2 or not fusion[i].get("bbox_mm"):
            continue
        best, best_d = None, None
        for n in ns:
            d = _fits(fusion[i], motion(moved[n]["before"], moved[n]["after"]), after)
            if best_d is None or d < best_d:
                best, best_d = n, d
        if best is not None and best_d < 1e-2:
            out[i] = best
    return out


def emit_joint(step, out, ctx):
    moved = step.get("occurrences_moved")
    if moved is None:
        if (ctx.get("schema") or 0) < 30:
            raise Skip("where the joint put the placements was not recorded (extract schema < 30)")
        st = step.get("state_step") or {}
        if st.get("bodies") and not st.get("unchanged"):
            # 16 Dec (MFT-Table-SchulladenFrontenGriffFrässung, Starr 1-3): the joint moves a
            # placement inside a linked design (VacuumPod:1+RechteckigmitEndstop:1), which the
            # extractor before 16 Dec did not list, yet Fusion's bodies moved. Not "nothing
            # moved": leave it to Fusion's state of this step.
            raise Skip(
                "the joint moved bodies, but not a placement the extractor recorded"
                " (one inside a linked design)"
            )
        return {"moved": 0}  # nothing moved: the joint only holds what is already in place
    fusion = ctx.get("fusion_bodies") or []
    stayed = _stayed(fusion, step.get("bodies_after"))
    linked = ctx.get("linked_placements") or {}
    claims = _claims(moved, fusion, stayed, step.get("bodies_after") or [], linked)
    # bodies of a component one of the moves names; the box test below is only for the rest
    owned = set()
    for mv in moved:
        comps = {mv.get("component")} | set(mv.get("inside") or [])
        owned |= {i for i, b in enumerate(fusion) if b.get("component") in comps}
    taken = set()  # a body moves with one motion only
    done = 0
    for n_mv, mv in enumerate(moved):
        before, after = mv.get("before"), mv.get("after")
        if not (
            isinstance(before, list) and len(before) == 16 and isinstance(after, list) and len(after) == 16
        ):
            raise Skip("a moved placement has no matrix")
        occ = linked.get(mv.get("full_path")) if mv.get("linked") else None
        if occ:
            rows = [r for r in _mat(after)[:3]]
            out.append(
                {
                    "command": "occurrence.move",
                    "params": {"occurrence": occ, "to_matrix": rows, "move_grounded": True},
                }
            )
            done += 1
            continue
        comps = {mv.get("component")} | set(mv.get("inside") or [])
        # 15 Dec (KugelVentil Starr 2): a component can have placements inside and outside the
        # moved one (EndstückMännlich), and a body names its component, not its placement. So of
        # those bodies only the ones whose place Fusion shows changed are moved.
        m = motion(before, after)
        idx = [
            i
            for i, b in enumerate(fusion)
            if b.get("solid") is not False
            and i not in stayed
            and claims.get(i, n_mv) == n_mv
            # a body of a component inside a linked design is not listed in `inside` (CNC-Steuerung's
            # BTT boards): it goes along when the motion puts it onto one of Fusion's new boxes
            and i not in taken
            and (
                b.get("component") in comps
                or (i not in owned and _fits(b, m, step.get("bodies_after") or []) < 1e-2)
            )
        ]
        taken |= set(idx)
        if not idx:
            continue  # a placement without solid bodies: nothing to move here
        bodies = []
        for i in idx:
            for sb in rebuilt_of(i, fusion, ctx):
                if sb not in bodies:
                    bodies.append(sb)
        flat = [round(v, 12) for row in m for v in row]
        out.append({"command": "solid.move", "params": {"bodies": bodies, "matrix": flat}})
        done += 1
    return {"moved": done}


def emit_snapshot(step, out, ctx):
    """A saved position of the assembly. Passing it in the timeline moves the placements to
    where it saved them (VacuumPod's Position1 lifts Oberteil by 25.5 mm), which the extractor
    records like a joint's motion. Without a recorded motion it changes nothing."""
    if not step.get("occurrences_moved"):
        return {"carried": True}
    return emit_joint(step, out, ctx)


def carry_nested(places, moved):
    """Move the placements inside a moved one along with it, in `places` ({path: (component,
    Fusion matrix)}). Fusion lists only the placement a joint or Snapshot moved, not the ones it
    holds (ParallelAnschlag's Position7 moves Schraubenfixierung:1, and FixierRing:1 inside it
    goes along unlisted); a sketch in such a placement was then put where it had been."""
    listed = {mv.get("full_path") for mv in moved or []}
    for mv in moved or []:
        path, before, after = mv.get("full_path"), mv.get("before"), mv.get("after")
        if not path or not (isinstance(before, list) and isinstance(after, list)):
            continue
        m = motion(before, after)
        for p, (comp, old) in list(places.items()):
            if p in listed or not p.startswith(path + "+") or not isinstance(old, list):
                continue
            n = _mul(m, _mat(old))
            places[p] = (
                comp,
                [
                    n[0][0],
                    n[0][1],
                    n[0][2],
                    n[0][3] / 10.0,
                    n[1][0],
                    n[1][1],
                    n[1][2],
                    n[1][3] / 10.0,
                    n[2][0],
                    n[2][1],
                    n[2][2],
                    n[2][3] / 10.0,
                    0.0,
                    0.0,
                    0.0,
                    1.0,
                ],
            )


def placement_events(timeline):
    """{path: [(position, before matrix or None)]}: each step that adds or moves a placement,
    with the matrix Fusion had for it just before a move (None for an add or a move without
    one). Built once per design for settle_from_later."""
    events = {}
    for k, s in enumerate(timeline or []):
        for key in ("occurrences_added", "occurrences_moved"):
            for mv in s.get(key) or []:
                p = mv.get("full_path")
                if not p:
                    continue
                b = mv.get("before") if key == "occurrences_moved" else None
                ok = isinstance(b, list) and len(b) == 16
                events.setdefault(p, []).append((k, b if ok else None))
    return events


def settle_from_later(places, events, k):
    """Take each placement's matrix from the next step that moves it, where nothing moves it or
    a placement holding it before then: that step's `before` is where Fusion has it now.

    17 Dec (ParallelAnschlag, FixierRing:1): Fusion recorded the placement at y = -39.6 mm when
    it was added and Position7 moved its parent by -150 mm, yet the bodies Extrusion1 makes in it
    sit at y = +2.9 mm, turned 90 degrees; Starr 2, four steps later, names that matrix as its
    `before`. A sketch in the component went where the carried placement was, 192.5 mm off."""
    for p in list(places):
        comp, old = places[p]
        nxt = None
        for q in [p] + [p[:i] for i in range(len(p)) if p[i] == "+"]:
            for pos, before in events.get(q) or []:
                if pos > k:
                    if nxt is None or pos < nxt[0] or (pos == nxt[0] and q == p):
                        nxt = (pos, before if q == p else None)
                    break
        if nxt and nxt[1] is not None:
            places[p] = (comp, nxt[1])

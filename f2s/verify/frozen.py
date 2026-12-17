# SPDX-License-Identifier: Apache-2.0
"""Taking Fusion's own state where a step cannot be rebuilt."""

import os
import re
import threading

from f2s.state import import_lost, lockstep_timeline, omit_extent, omit_extent_tol, omit_offset, vol_offset
from f2s.translate.structure import _import_name, state_files
from f2s.verify.lockstep import lockstep
from f2s.verify.match import _import_losses, _sig, _without_lost, explain_mismatch, match_bodies


def use_frozen_state(step, cmds, mark, ctx, cli, rec):
    """Crosslink 2026-11-15 (evening, schema 22): take a step's result from Fusion.

    Where a step could not be translated, did not build, or built something else, and the
    extractor wrote the bodies that step made or changed as a STEP file, those bodies replace
    their counterparts in the rebuild: the old ones are removed, the file is inserted, and the
    script carries on from Fusion's own state. The step is then geometry without a recipe
    ("frozen"); the steps before and after it stay editable. -> True if the state was taken
    """
    st = step.get("state_step") or {}
    after = step.get("bodies_after")
    if (
        st.get("frozen")
        and st.get("unchanged")
        and isinstance(after, list)
        and ctx.get("built") is not None
        and rec.get("status") in ("untranslated", "build-failed", "error")
    ):
        # Fusion says the step changed no solid body (a sketch, a position, a face moved by
        # nothing): there is no state to take over. If the rebuild still pairs with Fusion's
        # bodies, the step is left out: status "no-effect", the rebuild is as Fusion's and stays
        # editable, nothing of Fusion's geometry is taken over.
        solid = _without_lost([b for b in after if b.get("solid") is not False])
        names0, ok0, groups0 = match_bodies(solid, ctx["built"])
        if ok0:
            rec.update(
                status="no-effect",
                not_translated_because=rec.pop("reason", None),
                left_out="changes no solid body",
            )
            return True
        if step.get("entity") == "Occurrence" and names0.matched == len(solid):
            # A placement that takes its bodies away (KugelVentil: the second record of a linked
            # servo, after which its ten bodies are gone from Fusion's lists and from the final
            # design). Every Fusion body still has its partner; the rebuild's other bodies are
            # what the placement took away, so they go here instead of steps later.
            used = {b for pair in (names0.pairs or []) if pair for b in pair}
            gone = [b.get("name") for b in ctx["built"] if b.get("name") not in used]
            if gone:
                cmds.append({"command": "solid.remove", "params": {"bodies": gone}})
                built, err = lockstep(cli, cmds)
                if not err:
                    names1, ok1, groups1 = match_bodies(solid, built)
                    if ok1:
                        ctx.update(built=built, names=names1, groups=groups1)
                        rec.update(
                            status="translated",
                            commands=1,
                            not_translated_because=rec.pop("reason", None),
                            bodies_removed=len(gone),
                            lockstep={
                                "fusion_bodies": len(solid),
                                "built_bodies": len(built),
                                "matched": names1.matched,
                                "ok": True,
                            },
                        )
                        return True
                del cmds[mark:]
        return False
    if not (st.get("frozen") and st.get("file")) or not isinstance(after, list):
        return False
    path = os.path.join(ctx.get("src_dir") or "", st["file"])
    if not os.path.exists(path):
        return False
    after = _without_lost([b for b in after if b.get("solid") is not False])
    before = ctx.get("fusion_bodies") or []
    names, groups = ctx.get("names") or {}, ctx.get("groups") or {}
    now = {}
    for b in after:
        now.setdefault(b.get("name"), []).append(_sig(b))
    # counterparts of every body the step changed or used up
    old = []
    for b in before:
        if _sig(b) not in now.get(b.get("name"), []) and b.get("name") in names:
            old.extend(groups.get(b["name"]) or [names[b["name"]]])
    # 19 Nov: a step that built but did not match was paired after it was built, so its own new
    # bodies ("Body1 (2)" of a mirror) are among the counterparts. The step is undone below and
    # renaming them failed ("no body"): keep only bodies that stood before the step.
    if ctx.get("built_before") is not None:
        there = {b.get("name") for b in ctx["built_before"]}
        old = [o for o in old if o in there]
    saved = cmds[mark:]
    del cmds[mark:]
    if old:
        # The import that follows may give a new body the very name a removed one had, and a
        # name then means two bodies to every feature that uses it (Hose crank: the final
        # rename brought the removed bodies back). So the bodies leave under a name of their own.
        gone = []
        for n, o in enumerate(sorted(set(old))):
            # 19 Nov: a short name of its own. Bodies from an earlier Fusion state already carry
            # long names, and "<name> (replaced at step 8)" went past SolidCraft's 128 characters
            # (in one assembly the whole step was refused).
            tomb = "replaced at step {} #{}".format(step.get("index"), n)
            cmds.append({"command": "body.rename", "params": {"body": o, "name": tomb}})
            gone.append(tomb)
        cmds.append({"command": "solid.remove", "params": {"bodies": gone}})
        # 16 Dec: removing bodies of a linked design's placement takes them from its component,
        # which later placements of that design would share (GriffFrässung: VacuumPod:2 and :3
        # came in without the bodies Starr 1's state had replaced). Those get a copy of their own.
        for comp in ctx.get("linked_components") or {}:
            if any(comp in o for o in old):
                ctx.setdefault("linked_emptied", set()).add(comp)
    inserts = [
        {"command": "file.insert_step", "params": {"path": one, "name": _import_name(step, k)}}
        for k, one in enumerate(state_files(st, ctx.get("src_dir")))
    ]
    cmds.extend(inserts)
    built, err = lockstep(cli, cmds)
    ok, lost_now = False, []
    if not err:
        had = {b.get("name") for b in (ctx.get("built_before") or [])} | {
            b.get("name") for b in (ctx.get("built") or [])
        }
        fresh = {b.get("name") for b in built} - had
        names2, ok, groups2 = match_bodies(after, built, fresh)
        if not ok and names2.matched == len(after):
            # every Fusion body has its partner; what is left over are remains of steps that
            # went wrong earlier. Fusion's state is now in the model, so they can go.
            # 19 Nov: by pair, not by Fusion name. A file with a new copy of a component also
            # holds the copies already there, and in an assembly many bodies are called "Body1":
            # by name only one of them counted as used and paired bodies were removed.
            used = {b for pair in (names2.pairs or []) if pair for b in pair}
            left = [b.get("name") for b in built if b.get("name") not in used]
            # 16 Dec: under a name of their own, as the replaced bodies above (f2s.remove)
            from f2s.remove import remove_commands

            n_cmds = len(cmds)
            cmds.extend(remove_commands(left, "leftover at step {}".format(step.get("index"))))
            built2, err2 = lockstep(cli, cmds)
            if err2:
                del cmds[n_cmds:]
            else:
                built = built2
                names2, ok, groups2 = match_bodies(after, built, fresh)
                rec["leftovers_removed"] = len(left)
        if not ok:
            # 3 Dec: every rebuilt body has its partner and only Fusion bodies are left without
            # one. If SolidCraft says it left exactly such bodies out of the file, the state is
            # Fusion's less those bodies (see import_lost).
            alone = [b for b, pair in zip(after, names2.pairs or []) if not pair]
            used = {b for pair in (names2.pairs or []) if pair for b in pair}
            spare = [b.get("name") for b in built if b.get("name") not in used]
            if alone and not spare:
                refused = _import_losses(cli, inserts)
                # bodies of an expanded linked design are named "Body1 [<component>]"; the STEP
                # file, and so SolidCraft's warning, names them "Body1"
                bare = [re.sub(r" \[[^\]]*\]$", "", b.get("name") or "") for b in alone]
                if refused and len(alone) <= len(refused) and all(n in refused for n in bare):
                    lost_now = alone
                    ok = True
                else:
                    rec["import_losses"] = {
                        "refused": sorted(refused) if refused is not None else "not read",
                        "unpaired": [b.get("name") for b in alone][:10],
                        "count": len(alone),
                    }
    if not ok:
        del cmds[mark:]
        cmds.extend(saved)
        rec["frozen_state_tried"] = err or "bodies still do not pair up"
        if not err:
            # 20 Nov: say which bodies did not pair, as the lockstep check does
            try:
                rec["frozen_state_why"] = explain_mismatch(after, built, names2, groups2)[:6]
                rec["frozen_state_counts"] = {
                    "fusion": len(after),
                    "built": len(built),
                    "matched": names2.matched,
                }
            except Exception as e:
                rec["frozen_state_why"] = [f"explain failed: {e}"]
        return False
    was = rec.get("status")
    rec.update(
        status="frozen",
        commands=len(cmds) - mark,
        frozen_file=st["file"],
        frozen_because=(rec.get("reason") or "built, but not what Fusion had")
        if was != "translated"
        else "built, but not what Fusion had",
    )
    rec.pop("reason", None)
    # note how far SolidCraft measures each newly imported body from Fusion (see vol_offset)
    off = vol_offset.setdefault(threading.get_ident(), {})
    by_name = {b.get("name"): b for b in built}
    for fb, pair in zip(after, names2.pairs or []):
        if pair and len(pair) == 1 and pair[0] in fresh and fb.get("volume_mm3"):
            v = (by_name.get(pair[0]) or {}).get("volume_mm3")
            if v is not None:
                # also 0: a new body may take the name of one that had an offset
                off[pair[0]] = v - fb["volume_mm3"]
                # Fusion's geometry holds the features left out before (16 Dec)
                (omit_offset.get(threading.get_ident()) or {}).pop(pair[0], None)
                (omit_extent.get(threading.get_ident()) or {}).pop(pair[0], None)
                (omit_extent_tol.get(threading.get_ident()) or {}).pop(pair[0], None)
                if abs(off[pair[0]]) > 1e-9:
                    rec["volume_offsets"] = rec.get("volume_offsets", 0) + 1
    rec["lockstep"] = {
        "fusion_bodies": len(after),
        "built_bodies": len(built),
        "matched": len(names2),
        "ok": True,
    }
    if lost_now:
        import_lost.setdefault(threading.get_ident(), []).extend((b.get("name"), _sig(b)) for b in lost_now)
        rec["lost_on_import"] = [b.get("name") for b in lost_now]
        rec["lockstep"]["fusion_bodies"] -= len(lost_now)
    ctx["built"], ctx["names"], ctx["groups"] = built, names2, groups2
    ctx["sc_tl_len"] = len(lockstep_timeline.get(threading.get_ident()) or [])
    return True

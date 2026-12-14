# SPDX-License-Identifier: Apache-2.0
"""The final build, Fusion's volumes, grades and the geometry fallback."""

import json
import os
import subprocess

from f2s import config
from f2s.config import GEOMETRY_TOL, GOOD_GRADES, REBUILD_TOL


def verify(cli, script_path):
    """Build the translated script and report what SolidCraft actually made of it (disk cache)."""
    from f2s.verify import cache

    try:
        with open(script_path, encoding="utf-8") as fh:
            script = json.load(fh)
    except (OSError, ValueError):
        return _verify_engine(cli, script_path)
    return cache.call(
        "verify",
        cli,
        script,
        lambda: _verify_engine(cli, script_path),
        keep=lambda v: v.get("ok") or cache.keepable(v.get("error")),
    )


def _verify_engine(cli, script_path):
    # The CLI runs from its own directory, so the script must be addressed absolutely.
    script_path = os.path.abspath(script_path)
    try:
        p = subprocess.run(
            [cli, "eval", script_path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=config.VERIFY_TIMEOUT_S,
            cwd=os.path.dirname(cli) or None,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}
    txt = (p.stdout or "").strip()
    if not txt.startswith("{"):
        err = (p.stderr or p.stdout or "no output").strip().splitlines()
        return {"ok": False, "error": (err[0] if err else "no output")[:300]}
    d = json.loads(txt)
    t = d.get("total") or {}
    meshes = [b for b in d.get("bodies") or [] if b.get("measured_by") == "mesh"]
    if meshes:
        # Fusion's volume is of its solid bodies; leave inserted meshes out of the comparison.
        solid = [b for b in d.get("bodies") or [] if b.get("measured_by") != "mesh"]
        t = {
            "volume_mm3": sum(b.get("volume_mm3") or 0.0 for b in solid),
            "area_mm2": sum(b.get("area_mm2") or 0.0 for b in solid),
            "faces": sum(b.get("faces") or 0 for b in solid),
        }
        d = dict(d, body_count=len(solid))
    # Getting measurements back at all means every command ran: a failing step makes the CLI
    # report the error instead. Zero bodies is a legitimate result -- plenty of real designs are
    # sketch-only references with no solid in them -- so it is reported, not treated as failure.
    return {
        "ok": True,
        "bodies": d.get("body_count") or 0,
        "meshes": len(meshes),
        "solids": bool(d.get("body_count")),
        "volume_mm3": t.get("volume_mm3"),
        "area_mm2": t.get("area_mm2"),
        "faces": t.get("faces"),
    }


def fusion_volumes(export_dir):
    """Fusion's own volume per design, from the export manifest.

    Building without error only proves a script ran; it says nothing about whether the result is
    the part you started with. A rebuilt timeline and the STEP export of the same design should
    agree on how much material there is, and that is the only check here that can actually catch
    a translation that is quietly wrong -- a missed cut, a fillet on the wrong edge, an extrude
    that went the other way.
    """
    manifest = os.path.join(export_dir, "manifest.json")
    if not os.path.exists(manifest):
        return {}
    out = {}
    try:
        with open(manifest, encoding="utf-8") as fh:
            for r in json.load(fh).get("designs", []):
                m = r.get("measure") or {}
                if m.get("volume_mm3") and r.get("step"):
                    stem = os.path.splitext(r["step"].replace("\\", "/"))[0]
                    out[stem.lower()] = m["volume_mm3"]
    except Exception:
        return {}
    return out


def compare_to_fusion(report, rel_stem, volumes):
    """Judge a rebuilt design against Fusion's measurement of the original."""
    _judge(report, rel_stem, volumes)
    if report.get("bodies_lost_on_import") and report.get("fidelity") in ("exact", "exact-with-frozen-steps"):
        # 3 Dec: the rebuild lacks bodies SolidCraft could not import from a frozen state, so it
        # is not the design as Fusion has it, even when everything else pairs up
        report["fidelity"] = "partial-but-matching"
        report["fidelity_capped"] = "{} body(ies) lost on import".format(report["bodies_lost_on_import"])


def _judge(report, rel_stem, volumes):
    want = report.get("fusion_final_volume_mm3") or volumes.get(rel_stem.lower())
    v = report.get("verify") or {}
    if v.get("error") == "timeout":
        # Crosslink 2026-11-21: a build that ran out of time measured nothing; no grade (an
        # import was judged "volume-mismatch" here, and the retry at the end of a run missed it)
        report.pop("fidelity", None)
        return
    if report.get("import_bodies"):
        # imported with its hidden bodies: Fusion's volume in the manifest is of the visible
        # ones only, so this is judged body by body instead
        im = report.get("import_meshes") or {}
        meshes_ok = not im or (im["fusion"] == im["inserted"] and (v.get("meshes") or 0) == im["fusion"])
        report["fidelity"] = (
            "imported-as-is" if report["import_bodies"]["ok"] and meshes_ok else "volume-mismatch"
        )
        return
    if (
        v.get("ok")
        and report.get("fusion_final_bodies") == 0
        and report.get("fusion_final_meshes")
        and not v.get("bodies")
    ):
        # Crosslink 2026-11-16: a design with history whose result is meshes only (a mesh
        # inserted as its one step) has no volume to compare; it is judged by its meshes.
        if (v.get("meshes") or 0) == report["fusion_final_meshes"]:
            total = report.get("steps_total") or 0
            report["judged_by"] = "meshes (design has no solid or surface body)"
            if report["coverage"] >= 1.0:
                report["fidelity"] = "exact"
            elif total and report["steps_translated"] + (report.get("steps_frozen") or 0) >= total:
                report["fidelity"] = "exact-with-frozen-steps"
            else:
                report["fidelity"] = "partial-but-matching"
        else:
            report["fidelity"] = "volume-mismatch"
        return
    if want is None or not v.get("ok"):
        return
    if not v.get("volume_mm3"):
        if v.get("bodies"):
            # bodies stand there but SolidCraft measures no volume for them
            report["fusion_volume_mm3"] = want
            report["fidelity"] = "volume-mismatch"
        return
    got = v["volume_mm3"]
    drift = abs(got - want) / want if want else None
    report["fusion_volume_mm3"] = want
    report["volume_drift"] = drift
    if drift is not None and drift <= REBUILD_TOL:
        # Only a design whose every step translated can be called a faithful rebuild; a partial
        # one matching by luck is still partial. In between (schema 22): every step is either
        # translated or taken from Fusion as a frozen state.
        total = report.get("steps_total") or 0
        if report.get("direct_import"):
            report["fidelity"] = "imported-as-is"
        elif report["coverage"] >= 1.0:
            report["fidelity"] = "exact"
        elif total and report["steps_translated"] + (report.get("steps_frozen") or 0) >= total:
            report["fidelity"] = "exact-with-frozen-steps"
        else:
            report["fidelity"] = "partial-but-matching"
    elif (
        report.get("fusion_hidden_bodies")
        and report.get("final_bodies_match")
        and report.get("lockstep_steps")
        and report["lockstep_ok"] == report["lockstep_steps"]
    ):
        total = report.get("steps_total") or 0
        report["judged_by"] = "bodies (design has hidden bodies)"
        if report["coverage"] >= 1.0:
            report["fidelity"] = "exact"
        elif total and report["steps_translated"] + (report.get("steps_frozen") or 0) >= total:
            report["fidelity"] = "exact-with-frozen-steps"
        else:
            report["fidelity"] = "partial-but-matching"
    else:
        report["fidelity"] = "volume-mismatch"


def geometry_fallback(timeline_path, out_path, report, cli, export_step=None):
    """Crosslink 2026-11-21: every design gets a SolidCraft file that is right.

    A rebuild that does not match Fusion is still saved as <design>.sc (it may be close, and its
    history is worth looking at), but it is not the design. Next to it goes <design>.geometry.sc:
    Fusion's complete final state (every body, hidden ones too, and the meshes) imported as it is.
    No history, but the exact shape. The report says which file to trust. A design that matches
    gets no such file (an old one is removed)."""
    stem = os.path.splitext(out_path)[0]
    geo_json, geo_sc = stem + ".geometry.json", stem + ".geometry.sc"
    if report.get("direct_import") or report.get("fidelity") in GOOD_GRADES:
        for f in (geo_json, geo_sc):
            if os.path.exists(f):
                os.remove(f)
        report.pop("geometry_sc", None)
        return
    if not cli or not os.path.exists(cli):
        return
    try:
        with open(timeline_path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except Exception:
        return
    folder = os.path.dirname(os.path.abspath(timeline_path))
    final = os.path.join(folder, (doc.get("final_state") or {}).get("file") or "")
    if (doc.get("final_state") or {}).get("file") and os.path.exists(final):
        source, whole = "final state", final
    elif export_step and os.path.exists(export_step):
        source, whole = "safety export (visible bodies only)", export_step
    else:
        report["geometry_sc"] = {"error": "no STEP file of the design"}
        return
    cmds = []
    if not (source == "final state" and doc.get("final_bodies") == []):
        cmds.append({"command": "file.insert_step", "params": {"path": whole}})
    if source == "final state":
        for m in doc.get("final_meshes") or []:
            mp = os.path.join(folder, m.get("file") or "")
            if m.get("file") and os.path.exists(mp):
                cmds.append({"command": "file.insert_mesh", "params": {"path": mp}})
    if not cmds:
        return
    with open(geo_json, "w", encoding="utf-8") as fh:
        json.dump({"commands": cmds}, fh, indent=2)
    v = verify(cli, geo_json)
    rec = {"source": source}
    if not v.get("ok"):
        rec["error"] = v.get("error")
    else:
        from f2s.verify import cache

        def save():
            subprocess.run(
                [cli, "run", os.path.abspath(geo_json), "--save", os.path.abspath(geo_sc), "--quiet"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=600,
                cwd=os.path.dirname(cli) or None,
            )
            return True

        try:
            # Kept in the cache with the file itself: the saved bytes differ from run to run, and
            # an assembly that links this file (schema 29) has its content in every later key.
            cache.call("save-geometry", cli, {"commands": cmds}, save, saves=geo_sc)
        except Exception as e:
            rec["error"] = f"save: {e}"
        want = report.get("fusion_final_volume_mm3") or report.get("fusion_volume_mm3")
        if want and v.get("volume_mm3"):
            rec["volume_drift"] = abs(v["volume_mm3"] - want) / want
            rec["matches"] = rec["volume_drift"] <= GEOMETRY_TOL
        rec["bodies"], rec["meshes"] = v.get("bodies"), v.get("meshes")
    rec["file"] = os.path.basename(geo_sc) if os.path.exists(geo_sc) else None
    report["geometry_sc"] = rec
    with open(stem + ".coverage.json", "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

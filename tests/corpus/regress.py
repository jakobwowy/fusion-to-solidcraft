#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Regression check over a local corpus of real timelines.

The corpus is design data and never enters this repository: point the runner at a folder of
.timeline.json files (and their state files) on your own machine.

    python3 tests/corpus/regress.py run CORPUS OUT [--jobs 8]
        translate every timeline under CORPUS into OUT (--all --full --verify); engine answers come from the disk cache (f2s.verify.cache), so a second run costs engine time only where commands changed

    python3 tests/corpus/regress.py diff BASE NEW [--names]
        compare two runs: command scripts must be identical, coverage must not get worse

`diff` exits 0 when every script is identical, 1 when scripts differ but no design got worse,
2 when a design got worse (fewer editable steps, fewer steps translated or lockstep matches
without more editable steps, final bodies that no longer match Fusion even allowing for cosmetic
features left out) or went missing. A pure restructuring must end with 0. Without --names, designs are listed by number only,
so the output can go into an issue or pull request.
"""

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TRANSLATOR = os.path.join(ROOT, "timeline_to_solidcraft.py")

NOT_SCRIPTS = (".coverage.json", ".timeline.json")
NOT_SCRIPT_NAMES = {"rebuild-report.json", "state-wanted.json", "run-meta.json"}


def run(args):
    os.makedirs(args.out, exist_ok=True)
    cmd = [
        sys.executable,
        TRANSLATOR,
        args.corpus,
        "--all",
        "--full",
        "--verify",
        "--outdir",
        args.out,
        "--jobs",
        str(args.jobs),
    ]
    print(" ".join(cmd))
    return subprocess.call(cmd)


def _files(root):
    """{relative path: absolute path} of every script and coverage file of a run."""
    scripts, cover = {}, {}
    for d, _, names in os.walk(root):
        for n in names:
            rel = os.path.relpath(os.path.join(d, n), root)
            if n.endswith(".coverage.json"):
                cover[rel[: -len(".coverage.json")]] = os.path.join(d, n)
            elif n.endswith(".json") and not n.endswith(NOT_SCRIPTS) and n not in NOT_SCRIPT_NAMES:
                scripts[rel[: -len(".json")]] = os.path.join(d, n)
    return scripts, cover


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _summary(cov):
    steps = cov.get("steps") or []
    return {
        "translated": cov.get("steps_translated", 0),
        "lockstep_ok": cov.get("lockstep_ok", 0),
        # Grades need --against (an export tree); the final match needs only the timeline.
        "final_match": bool(cov.get("final_bodies_match")),
        # 16 Dec: matching except for cosmetic features left out (they are added later)
        "final_loose": bool(cov.get("final_bodies_match") or cov.get("final_match_except_omitted")),
        "editable": (cov.get("editability") or {}).get("editable"),
        "status": [(s.get("index"), s.get("status")) for s in steps],
        # 16 Dec: not migrated because Fusion itself shows faults (repaired there first)
        "repair_first": bool(cov.get("fusion_repair_first")),
    }


def _compare(old, new):
    """(reasons new is worse, reasons new is better, notes) for one design, written old -> new.

    16 Dec: a cosmetic feature left out instead of frozen makes the final comparison strict-only
    different and may lower the translated count while more of the design stays editable. That
    is noted, not counted as worse: worse is fewer editable steps, or a final result that no
    longer matches even allowing for the features left out.
    """
    worse, better, notes = [], [], []
    if new.get("repair_first") != old.get("repair_first"):
        notes.append("held back: Fusion shows faults, repair there first" if new.get("repair_first") else "no longer held back for Fusion faults")
        return worse, better, notes
    more_editable = old.get("editable") is not None and new.get("editable") is not None
    if more_editable and new["editable"] != old["editable"]:
        (worse if new["editable"] < old["editable"] else better).append(
            f"editable steps {old['editable']} -> {new['editable']}"
        )
    for key, label in (("translated", "translated"), ("lockstep_ok", "lockstep matches")):
        if new[key] != old[key]:
            line = f"{label} {old[key]} -> {new[key]}"
            if new[key] < old[key] and more_editable and new["editable"] > old["editable"]:
                notes.append(line)
            else:
                (worse if new[key] < old[key] else better).append(line)
    if old.get("final_loose", old["final_match"]) != new.get("final_loose", new["final_match"]):
        (better if new["final_loose"] else worse).append(
            "final bodies " + ("now match Fusion" if new["final_loose"] else "no longer match Fusion")
        )
    elif old["final_match"] != new["final_match"]:
        notes.append(
            "final bodies "
            + ("now match exactly" if new["final_match"] else "match except for cosmetic features left out")
        )
    return worse, better, notes


def _script(path, run_root):
    """A script with its run's own folder written as <run>: an assembly links the designs of the
    run it belongs to by absolute path (schema 29). That folder differs between two runs, and a
    run moved after it was made (a new reference) still names the folder it was made in, so a
    path is cut at the first folder that stands at the top of the run."""
    import re

    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    tops = [d for d in os.listdir(run_root) if os.path.isdir(os.path.join(run_root, d))]
    for top in tops:
        text = re.sub(
            r'"(?:[^"\\]|\\.)*?/' + re.escape(json.dumps(top)[1:-1]) + r"/", '"<run>/' + top + "/", text
        )
    return json.loads(text)


def diff(args):
    sa, ca = _files(args.base)
    sb, cb = _files(args.new)
    keys = sorted(set(sa) | set(sb) | set(ca) | set(cb))
    label = {k: (k if args.names else f"design {i + 1}") for i, k in enumerate(keys)}
    changed, worse, better, missing, noted = [], [], [], [], []
    for k in keys:
        if k in sa and k not in sb or k in ca and k not in cb:
            missing.append(k)
            continue
        if k in sa and _script(sa[k], args.base) != _script(sb[k], args.new):
            changed.append(k)
        if k in ca:
            a, b = _summary(_load(ca[k])), _summary(_load(cb[k]))
            w, g, n = _compare(a, b)
            if w:
                worse.append((k, w + g + n))
            elif g:
                better.append((k, g + n))
            elif n:
                noted.append((k, n))
    print(
        f"designs: {len(keys)}  scripts changed: {len(changed)}  worse: {len(worse)}  better: {len(better)}  missing: {len(missing)}"
    )
    for k in changed:
        print(f"  script changed: {label[k]}")
    for k, w in better:
        print("  better: {}: {}".format(label[k], "; ".join(w)))
    for k, w in noted:
        print("  note: {}: {}".format(label[k], "; ".join(w)))
    for k, w in worse:
        print("  WORSE: {}: {}".format(label[k], "; ".join(w)))
    for k in missing:
        print(f"  MISSING: {label[k]}")
    if worse or missing:
        return 2
    return 1 if changed else 0


def main():
    ap = argparse.ArgumentParser(description="Regression check over a local corpus of real timelines.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("corpus")
    r.add_argument("out")
    r.add_argument("--jobs", type=int, default=8)
    d = sub.add_parser("diff")
    d.add_argument("base")
    d.add_argument("new")
    d.add_argument("--names", action="store_true")
    args = ap.parse_args()
    return run(args) if args.cmd == "run" else diff(args)


if __name__ == "__main__":
    sys.exit(main())

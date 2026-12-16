#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The open steps of a corpus run, grouped by cause and ordered by effect times count.

    python3 tests/corpus/rank.py OUT [--top 30] [--names] [--json FILE]

OUT is a run's output folder (regress.py run). Per cause (the step's kind and its reason with
numbers and names taken out):

- steps:   open steps with this cause, and in how many designs
- dead:    translated steps a frozen step of this cause makes ineffective (its Fusion geometry
           replaces the bodies they built; see f2s.impact.editability)
- final:   designs whose finished rebuild differs from Fusion and that have a step of this cause
           that was neither translated nor replaced by Fusion's geometry (or, when the design has
           none of those, any open step), with the size of the difference
- score:   steps + dead + per such design 10 + |largest body volume difference %| / 5 +
           largest offset mm / 10 (each capped), so a cause that falsifies a result outranks many
           cosmetic ones, and a cause that recurs outranks a single case of the same weight

Kernel causes (kernel-limit, kernel-error) are listed with their rank too: they are reported to
SolidCraft, not worked around. Without --names, designs are counted, not named.
"""

import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from f2s.impact import final_deviation  # noqa: E402
from f2s.report import classify, open_steps  # noqa: E402

SILENT = ("untranslated", "build-failed", "error", "skipped")
WHO = {
    "kernel-limit": "kernel",
    "kernel-error": "kernel",
    "linked-missing": "data",
    "no-data": "data",
    "mesh-base": "data",
    "no-effect": "done",
}


def _key(entity, raw):
    raw = re.sub(r"'[^']*'|\"[^\"]*\"|`[^`]*`", "'x'", raw or "")
    raw = re.sub(r"^error: step \d+ \(([\w.]+)\): ", r"\1: ", raw)
    raw = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", raw)
    raw = re.sub(r"[-+]?\d[\d.]*", "#", raw)
    return entity or "?", " ".join(raw.split())[:110]


def _deviation_points(dev):
    return (
        10.0
        + min(abs(dev.get("max_body_volume_pct") or dev.get("volume_pct") or 0.0), 100.0) / 5.0
        + min(dev.get("max_offset_mm") or 0.0, 200.0) / 10.0
    )


def rank(out):
    groups = collections.defaultdict(
        lambda: {"steps": 0, "designs": set(), "dead": 0, "final": {}, "category": None, "example": None}
    )
    designs = {"total": 0, "matching": 0, "editable": 0, "with_effect": 0, "held_back": []}
    for d, _, names in os.walk(out):
        for n in names:
            if not n.endswith(".coverage.json"):
                continue
            path = os.path.join(d, n)
            design = os.path.relpath(path, out)[: -len(".coverage.json")]
            with open(path, encoding="utf-8") as fh:
                cov = json.load(fh)
            designs["total"] += 1
            if cov.get("fusion_repair_first"):
                # 16 Dec: not migrated, Fusion shows faults; repaired there, not in the converter
                designs["held_back"].append(design)
                continue
            designs["matching"] += bool(cov.get("final_bodies_match"))
            ed = cov.get("editability") or {}
            designs["editable"] += ed.get("editable") or 0
            designs["with_effect"] += ed.get("steps_with_effect") or 0
            dead = {s.get("index"): len(s.get("dead_steps") or []) for s in cov.get("steps") or []}
            status = {s.get("index"): s.get("status") for s in cov.get("steps") or []}
            opened = open_steps(cov)
            dev = final_deviation(cov) if (cov.get("steps_total") or 0) > 0 else None
            blamed = [
                o for o in opened if status.get(o["index"]) in SILENT and o.get("category") != "no-effect"
            ]
            if dev is not None and not blamed:
                blamed = [o for o in opened if o.get("category") != "no-effect"]
            blamed_idx = {o["index"] for o in blamed}
            for o in opened:
                raw = o.get("raw") or o.get("why") or ""
                g = groups[_key(o.get("entity"), raw)]
                g["steps"] += 1
                g["designs"].add(design)
                g["dead"] += dead.get(o["index"], 0)
                g["category"] = g["category"] or o.get("category") or classify(raw)[0]
                g["example"] = g["example"] or design
                if dev is not None and o["index"] in blamed_idx:
                    g["final"][design] = dev
    rows = []
    for (entity, reason), g in groups.items():
        score = g["steps"] + g["dead"] + sum(_deviation_points(v) for v in g["final"].values())
        if g["category"] == "no-effect":
            score = 0.0  # left out because Fusion's result does not change: already faithful
        rows.append(
            {
                "entity": entity,
                "reason": reason,
                "category": g["category"],
                "who": WHO.get(g["category"], "converter"),
                "steps": g["steps"],
                "designs": sorted(g["designs"]),
                "dead": g["dead"],
                "final": g["final"],
                "score": round(score, 1),
                "example": g["example"],
            }
        )
    rows.sort(key=lambda r: (-r["score"], -r["steps"]))
    return designs, rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--names", action="store_true")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()
    designs, rows = rank(args.out)
    share = designs["editable"] / designs["with_effect"] if designs["with_effect"] else 0.0
    print(
        f"{designs['total']} designs, final bodies match {designs['matching']}; "
        f"steps with an effect that stay editable: {designs['editable']}/{designs['with_effect']} ({100 * share:.0f} %)"
    )
    if designs["held_back"]:
        print(f"held back, repair in Fusion first: {len(designs['held_back'])}: " + ", ".join(os.path.basename(d) for d in designs["held_back"]))
    print(f"{'score':>6} {'steps':>5} {'dsg':>3} {'dead':>4} {'final':>5}  {'who':9} cause")
    for r in rows[: args.top]:
        fin = ""
        if r["final"]:
            worst = max(r["final"].values(), key=_deviation_points)
            fin = " | final: " + ", ".join(f"{k} {v}" for k, v in worst.items())
        ex = f"  [{os.path.basename(r['example'])}]" if args.names else ""
        print(
            f"{r['score']:6.1f} {r['steps']:5d} {len(r['designs']):3d} {r['dead']:4d} {len(r['final']):5d}  "
            f"{r['who']:9} {r['entity']}: {r['reason']}{fin}{ex}"
        )
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"designs": designs, "causes": rows}, fh, indent=2, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

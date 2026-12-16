# SPDX-License-Identifier: Apache-2.0
"""Fusion script (run through the Fusion MCP `script` feature): is a design sound in Fusion?

16 Dec, Jakob: broken Fusion designs are not migrated; their faults are fixed in Fusion first.
For each design id in IDS: open it hidden, list timeline items whose health is not healthy
(with Fusion's message) and linked placements whose reference is out of date, close it
without saving. Prints one JSON line per design.
"""

import json

import adsk.core
import adsk.fusion

IDS = []  # filled in by the caller: lineage urns from the extracts' "id"
OUT = ""  # filled in by the caller: a JSON-lines file; designs already in it are skipped



def check(app, urn):
    out = {"id": urn}
    f = app.data.findFileById(urn)
    if f is None:
        out["error"] = "file not found"
        return out
    out["name"] = f.name
    doc = app.documents.open(f, False)
    try:
        design = adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))
        bad = []
        if design and design.designType == adsk.fusion.DesignTypes.ParametricDesignType:
            tl = design.timeline
            for i in range(tl.count):
                it = tl.item(i)
                h = it.healthState
                if h in (adsk.fusion.FeatureHealthStates.WarningFeatureHealthState,
                         adsk.fusion.FeatureHealthStates.ErrorFeatureHealthState):
                    names = {v: k for k, v in vars(adsk.fusion.FeatureHealthStates).items() if k.endswith("State")}
                    bad.append({"index": i, "name": it.name, "state": names.get(h, h),
                                "message": (it.errorOrWarningMessage or "")[:200]})
        out["faults"] = bad
        stale = []
        for ref in doc.documentReferences:
            if ref.isOutOfDate:
                stale.append({"name": ref.dataFile.name if ref.dataFile else "?", "version": ref.version})
        out["out_of_date_links"] = stale
    finally:
        doc.close(False)
    return out


def run(_context: str):
    import os

    app = adsk.core.Application.get()
    done = set()
    if OUT and os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as fh:
            done = {json.loads(line).get("id") for line in fh if line.strip()}
    for urn in IDS:
        if urn in done:
            continue
        try:
            rec = check(app, urn)
        except Exception as e:
            rec = {"id": urn, "error": str(e)[:200]}
        line = json.dumps(rec, ensure_ascii=False)
        if OUT:
            with open(OUT, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        print(line)

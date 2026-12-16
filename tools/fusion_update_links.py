# SPDX-License-Identifier: Apache-2.0
"""Fusion script (MCP `script` feature): bring a design's linked designs to their latest version.

16 Dec, Jakob: faults Fusion shows are repaired in Fusion before a design is migrated. For each id
in IDS: open the design, note its faults, take the latest version of every out-of-date linked
design, recompute, and save only when no fault is new and fewer links are stale; otherwise close
without saving. Fusion keeps every saved version, so a save can be undone there. Appends one JSON
line per design to OUT.
"""

import json

import adsk.core
import adsk.fusion

IDS = []
OUT = ""
DESCRIPTION = "Linked designs updated to their latest version (before migration to SolidCraft)"


def faults(design):
    bad = set()
    tl = design.timeline
    for i in range(tl.count):
        it = tl.item(i)
        if it.healthState in (adsk.fusion.FeatureHealthStates.WarningFeatureHealthState,
                              adsk.fusion.FeatureHealthStates.ErrorFeatureHealthState):
            bad.add((it.name, (it.errorOrWarningMessage or "")[:120]))
    return bad


def stale(doc):
    return [r for r in doc.documentReferences if r.isOutOfDate]


def repair(app, urn):
    rec = {"id": urn}
    f = app.data.findFileById(urn)
    if f is None:
        rec["error"] = "file not found"
        return rec
    rec["name"] = f.name
    doc = app.documents.open(f, True)
    saved = False
    try:
        design = adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))
        before, links = faults(design), stale(doc)
        rec["stale_before"] = [r.dataFile.name for r in links]
        rec["updated"] = [r.dataFile.name for r in links if r.getLatestVersion()]
        design.computeAll()
        after, left = faults(design), stale(doc)
        rec["stale_after"] = [r.dataFile.name for r in left]
        rec["new_faults"] = sorted(after - before)
        rec["faults_after"] = len(after)
        if not rec["new_faults"] and len(left) < len(links):
            doc.save(DESCRIPTION)
            saved = True
        rec["saved"] = saved
    finally:
        doc.close(False)
    return rec


def run(_context: str):
    app = adsk.core.Application.get()
    for urn in IDS:
        try:
            rec = repair(app, urn)
        except Exception as e:
            rec = {"id": urn, "error": str(e)[:300]}
        line = json.dumps(rec, ensure_ascii=False)
        if OUT:
            with open(OUT, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        print(line)

#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""List, per Fusion feature type, which values the extractor recorded and where.

    python3 tools/field_inventory.py TIMELINE_FOLDER [--type HoleFeature] [> fields.md]

For every feature type in the timelines under the folder: how many steps, which fields the
extractor wrote flat on the step, and which keys the reflection holds under `x.props` and
`x.inputs`, each with the number of steps that had it. Read this before writing or changing a
handler: a value the flat record leaves out is often there in `x.props` (a hole's target face,
a symmetric flag). Prints Markdown and no design names, only Fusion's own type and key names.
"""

import argparse
import collections
import glob
import json
import os

# fields every step carries, whatever its type
COMMON = {
    "index",
    "name",
    "entity",
    "suppressed",
    "t",
    "state",
    "state_step",
    "bodies_after",
    "x",
    "parent_component",
    "probe",
}


def inventory(folder, only=None):
    steps = collections.Counter()
    flat, props, inputs = (collections.defaultdict(collections.Counter) for _ in range(3))
    for path in glob.glob(os.path.join(folder, "**", "*.timeline.json"), recursive=True):
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        for s in doc.get("timeline") or []:
            kind = s.get("entity") or "unknown"
            if only and kind != only:
                continue
            steps[kind] += 1
            for k, v in s.items():
                if k not in COMMON and v not in (None, "", [], {}):
                    flat[kind][k] += 1
            x = s.get("x") or {}
            for k, v in (x.get("props") or {}).items():
                if v not in (None, "", [], {}):
                    props[kind][k] += 1
            for k, v in (x.get("inputs") or {}).items():
                if v not in (None, "", [], {}):
                    inputs[kind][k] += 1
    return steps, flat, props, inputs


def fmt(counter):
    return ", ".join(f"`{k}` {n}" for k, n in sorted(counter.items())) or "none"


def main():
    ap = argparse.ArgumentParser(description="Which values the extractor recorded, per feature type.")
    ap.add_argument("folder")
    ap.add_argument("--type", help="one Fusion feature type only, e.g. HoleFeature")
    args = ap.parse_args()
    steps, flat, props, inputs = inventory(args.folder, args.type)
    print("# Recorded fields per feature type\n")
    print(f"{sum(steps.values())} steps of {len(steps)} types. Numbers: steps that had the field.\n")
    for kind, n in steps.most_common():
        print(f"## {kind} ({n} steps)\n")
        print("- **flat:** " + fmt(flat[kind]))
        print("- **x.props:** " + fmt(props[kind]))
        print("- **x.inputs:** " + fmt(inputs[kind]) + "\n")


if __name__ == "__main__":
    main()

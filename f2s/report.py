# SPDX-License-Identifier: Apache-2.0
"""The conversion report people read: which Fusion steps did not become SolidCraft features, and why.

The coverage JSON holds every detail; this turns it into plain text, one file per design
(`<design>.report.md`) and one for a whole run (`conversion-report.md`). A step SolidCraft's kernel
cannot build is reported, not worked around: Fusion's geometry is taken over at that point and the
report says so.
"""

import os
import re

# what happened to a step, in words; translated and carried steps are not listed
OUTCOME = {
    "frozen": "Fusion's geometry taken over (not editable here)",
    "build-failed": "left out, the rebuild stops short of it",
    "untranslated": "not converted",
    "skipped": "left out",
    "no-effect": "left out, changes nothing in Fusion",
    "omitted": "left out (cosmetic, the kernel cannot build it), to be added later",
    "approximated": "added at the end the way the kernel allows (fewer edges or a smaller size)",
}

# (category, test on the raw reason, plain explanation); the first that matches wins
_RULES = [
    (
        "kernel-limit",
        re.compile(r"would lose its boundary"),
        "SolidCraft deletes no part of a surface split into several faces; Fusion deletes and heals it",
    ),
    (
        "kernel-limit",
        re.compile(
            r"larger than the faces beside its edges allow|no distance tried builds|narrows to a point"
        ),
        "SolidCraft cannot make it this large here; Fusion lets it run past the neighbouring face",
    ),
    (
        "kernel-error",
        re.compile(r"SMLib|blend failed|not a closed solid|Corner|kernel", re.I),
        "SolidCraft's geometry kernel failed on it",
    ),
    (
        "kernel-limit",
        # 18 Dec (VacuumPadRoundWithORing Fase1): the message names edges meeting tangentially,
        # which read as an edge pick; it is a corner SMLib's blends do not handle
        re.compile(r"a convex and a concave round meeting|meets a corner of this kind"),
        "SMLib's blends do not handle this kind of corner; Fusion builds it",
    ),
    (
        "edge-selection",
        re.compile(r"equally near \d+ edges|is smooth|tangentially|no edge at \[|is where \d+ edges meet"),
        "the edge picked from Fusion does not identify one sharp edge in SolidCraft",
    ),
    (
        "differs",
        re.compile(r"built, but not what Fusion had|differs"),
        "built, but the result is not Fusion's",
    ),
    (
        "suppressed",
        re.compile(r"suppressed in Fusion"),
        "suppressed in Fusion",
    ),
    (
        "no-data",
        re.compile(r"no edge geometry captured|could not be read|no readable|not captured", re.I),
        "Fusion did not give enough data about it",
    ),
    (
        "mesh-base",
        re.compile(r"mesh base"),
        "part of a mesh converted in Fusion; the model after it comes from Fusion",
    ),
    (
        "linked-missing",
        re.compile(r"no recipe for them \(linked design\)|linked design that is not inserted"),
        "a linked design that was not converted in this run; convert it too and the assembly links it",
    ),
    (
        "not-supported",
        re.compile(
            r"no mapping|not supported|not translated yet|not a sketch profile|selection holds|no recipe|needs sketch|linked design|cannot",
            re.I,
        ),
        "the converter does not handle this yet",
    ),
]

CATEGORY_TITLE = {
    "kernel-limit": "Beyond what SolidCraft's kernel can build",
    "kernel-error": "SolidCraft kernel error",
    "edge-selection": "Edge selection",
    "differs": "Built, but different from Fusion",
    "not-supported": "Not supported by the converter yet",
    "no-data": "Missing data from Fusion",
    "linked-missing": "Linked design not converted in this run",
    "mesh-base": "Mesh converted in Fusion",
    "no-effect": "Changes nothing in Fusion (left out)",
    "suppressed": "Suppressed in Fusion",
    "other": "Other",
}

_LIMIT = re.compile(r"limits the radius to ([0-9.]+) mm|largest distance that fits is ([0-9.]+) mm")


def raw_reason(step):
    return (
        step.get("frozen_because")
        or step.get("omitted_because")
        or step.get("reason")
        or step.get("not_translated_because")
        or step.get("left_out")
        or ""
    )


def classify(raw):
    """(category, plain explanation) for the raw reason a step carries."""
    for cat, rx, text in _RULES:
        if rx.search(raw or ""):
            m = _LIMIT.search(raw or "")
            if cat == "kernel-limit" and m:
                text += f" (largest size that fits: {m.group(1) or m.group(2)} mm)"
            return cat, text
    return "other", ""


def _short(raw, n=180):
    raw = re.sub(r"^error: step \d+ \(([\w.]+)\): ", r"\1: ", (raw or "").strip())
    raw = " ".join(raw.split())
    return raw if len(raw) <= n else raw[: n - 1] + "…"


def open_steps(cov):
    """The steps worth telling: not converted, with their outcome and reason."""
    out = []
    for s in cov.get("steps") or []:
        st = s.get("status")
        if st in ("translated", "carried"):
            continue
        raw = raw_reason(s)
        cat, text = classify(raw)
        if st == "no-effect":
            # Fusion's own result does not change here, so leaving it out is the faithful rebuild
            cat, text = "no-effect", "changes nothing in Fusion, so it is left out"
        if cat == "differs":
            # the step check before freezing says how far apart the two results were
            why = ((s.get("lockstep_before_freeze") or {}).get("why") or [None])[0]
            if why:
                raw = f"{raw}: {why}"
        outcome = OUTCOME.get(st, st)
        kept = (s.get("omitted") or {}).get("edge_sets_kept")
        if st == "omitted" and kept:
            # 21 Dec: the edge sets that built stay in the rebuild, only the refused ones are left out
            left = len((s.get("omitted") or {}).get("commands") or [])
            outcome = f"partly left out: {kept} of {kept + left} edge sets built, the rest to be added later"
        out.append(
            {
                "index": s.get("index"),
                "name": s.get("name"),
                "entity": s.get("entity"),
                "status": st,
                "outcome": outcome,
                "category": cat,
                "explanation": text,
                "raw": _short(raw),
            }
        )
    return out


def _cell(t):
    return str(t if t is not None else "").replace("|", "\\|")


def _repair_lines(rep):
    """What to repair in Fusion first, as Markdown list lines."""
    import re

    out = []
    for f in rep.get("faults") or []:
        msg = re.sub(r"<[^>]+>", " ", f.get("message") or "").strip()
        state = "error" if "Error" in (f.get("state") or "") else "warning"
        out.append("- step {} {}: {} in Fusion: {}".format(f.get("index"), f.get("name"), state, msg[:160]))
    for link in rep.get("out_of_date_links") or []:
        out.append(
            "- linked design {} is not at its latest version (placed: v{})".format(
                link.get("name"), link.get("version")
            )
        )
    return out


def design_report(cov):
    """The report of one design as Markdown."""
    rep = cov.get("fusion_repair_first")
    if rep:
        # 16 Dec, Jakob: a design Fusion shows faults in is repaired there first, not migrated
        return (
            "\n".join(
                [
                    "# Conversion report: {}".format(cov.get("design") or cov.get("stem") or "?"),
                    "",
                    "Not migrated: Fusion itself shows faults in this design (checked {}). Repair them in".format(
                        rep.get("checked") or "?"
                    ),
                    "Fusion, save, extract the design again, then convert it.",
                    "",
                    *_repair_lines(rep),
                ]
            )
            + "\n"
        )
    total = cov.get("steps_total") or len(cov.get("steps") or [])
    steps = open_steps(cov)
    major = [s for s in steps if s["status"] not in ("skipped", "no-effect")]
    minor = [s for s in steps if s["status"] in ("skipped", "no-effect")]
    done = total - len(steps)
    lines = ["# Conversion report: {}".format(cov.get("design") or cov.get("stem") or "?"), ""]
    lines.append(
        f"{done} of {total} timeline steps became SolidCraft features, {len(major)} not converted."
        + (f" {len(minor)} left out because they change nothing or are suppressed." if minor else "")
    )
    fm = cov.get("final_bodies_match")
    if fm is not None:
        if not fm and cov.get("final_match_except_omitted"):
            state = "match Fusion except for the {} cosmetic feature(s) left out below".format(
                cov.get("steps_omitted")
            )
        else:
            state = (
                "match Fusion" if fm else "do not match Fusion (see the steps below and the coverage file)"
            )
        lines.append("Final bodies: {}.".format(state))
    lines.append("")
    if not major:
        lines.append("Every step that changes the model was converted.")
    else:
        lines += [
            "## Not converted",
            "",
            "| Step | Feature | Type | What happened | Why |",
            "|---|---|---|---|---|",
        ]
        for s in major:
            why = s["explanation"] or s["raw"]
            if s["explanation"] and s["raw"]:
                why += " (details: “{}”)".format(s["raw"])
            lines.append(
                "| {} | {} | {} | {} | {} |".format(
                    s["index"], _cell(s["name"]), _cell(s["entity"]), _cell(s["outcome"]), _cell(why)
                )
            )
        lines += [
            "",
            "Where Fusion's geometry was taken over, the steps after it are built on Fusion's body; the",
            "result is the same part, but this step cannot be edited in SolidCraft.",
        ]
    if minor:
        lines += ["", "## Left out", ""]
        for s in minor:
            lines.append(
                "- step {} {} ({}): {}".format(
                    s["index"],
                    s["name"],
                    s["entity"],
                    "changes nothing in Fusion"
                    if s["status"] == "no-effect"
                    else s["explanation"] or s["raw"],
                )
            )
    return "\n".join(lines) + "\n"


def write_design_report(cov, stem):
    path = stem + ".report.md"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(design_report(cov))
    return path


def run_report(reports):
    """The report of a whole run as Markdown: one line per design, then every open step by reason."""
    rows, by_cat = [], {}
    for r in sorted(reports, key=lambda r: str(r.get("design") or r.get("stem") or "")):
        steps = [s for s in open_steps(r) if s["status"] not in ("skipped", "no-effect")]
        name = r.get("design") or r.get("stem") or "?"
        total = r.get("steps_total") or len(r.get("steps") or [])
        fm = r.get("final_bodies_match")
        if r.get("fusion_repair_first"):
            rows.append("| {} | – / {} | – | repair in Fusion first |".format(_cell(name), total))
            continue
        rows.append(
            "| {} | {} / {} | {} | {} |".format(
                _cell(name),
                total - len(steps),
                total,
                len(steps),
                "yes"
                if fm
                else (
                    "all but left-out edges"
                    if r.get("final_match_except_omitted")
                    else ("no" if fm is not None else "–")
                ),
            )
        )
        for s in steps:
            by_cat.setdefault(s["category"], []).append((name, s))
    n_open = sum(len(v) for v in by_cat.values())
    lines = [
        "# Conversion report",
        "",
        f"{len(rows)} designs, {n_open} steps not converted.",
        "",
        "| Design | Steps converted | Not converted | Final bodies match |",
        "|---|---|---|---|",
        *rows,
    ]
    order = list(CATEGORY_TITLE)
    for cat in sorted(by_cat, key=lambda c: order.index(c) if c in order else len(order)):
        items = by_cat[cat]
        lines += ["", f"## {CATEGORY_TITLE.get(cat, cat)} ({len(items)})", ""]
        for name, s in items:
            lines.append(
                "- {}, step {} {} ({}): {}".format(
                    name, s["index"], s["name"], s["entity"], s["raw"] or s["explanation"]
                )
            )
    return "\n".join(lines) + "\n"


def write_run_report(reports, outdir):
    path = os.path.join(outdir, "conversion-report.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(run_report(reports))
    return path

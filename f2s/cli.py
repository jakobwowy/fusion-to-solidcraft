# SPDX-License-Identifier: Apache-2.0
"""The command line: one design or a whole library."""

import argparse
import glob
import json
import os
import sys
import time

from f2s import config
from f2s.config import DEFAULT_CLI, HOME, STATE_WANTED_CAP
from f2s.pipeline import one
from f2s.report import write_run_report
from f2s.verify import cache
from f2s.verify.grade import compare_to_fusion, fusion_volumes, geometry_fallback
from f2s.verify.session import end_session


def _stem(f, root):
    return os.path.relpath(f, root).replace("\\", "/")[: -len(".timeline.json")]


def design_links(files, root):
    """Per design of the run (as stem under the corpus root) the design paths its linked
    placements name."""
    out = {}
    for f in files:
        names = out.setdefault(_stem(f, root), set())
        try:
            with open(f, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            continue
        for step in doc.get("timeline") or []:
            link = step.get("link") if isinstance(step, dict) else None
            if isinstance(link, dict) and link.get("path"):
                names.add(link["path"])
    return out


def link_levels(files, root):
    """Build order for designs that others link: a design comes after every design it links.

    18 Dec (VacuumPod in the MFT table links a screw): with all linked designs in one parallel
    group, an assembly that is itself linked could start before the design it links had written
    its translation, and the result changed from run to run. -> list of index groups, deepest
    first; designs nobody links form the last group.
    """
    links = design_links(files, root)
    linked = set().union(*links.values()) if links else set()
    depth = {}

    def level(stem, seen=()):
        if stem in depth:
            return depth[stem]
        if stem in seen:  # a cycle: build its members together
            return 0
        kids = [k for k in links.get(stem, ()) if k in links]
        depth[stem] = 1 + max((level(k, seen + (stem,)) for k in kids), default=-1)
        return depth[stem]

    groups = {}
    rest = []
    for i, f in enumerate(files):
        stem = _stem(f, root)
        if stem in linked:
            groups.setdefault(level(stem), []).append(i)
        else:
            rest.append(i)
    return [groups[k] for k in sorted(groups)] + [rest]


def run_fingerprint(args):
    """What every result of a run depends on besides the design's own files."""

    def stamp(path):
        try:
            st = os.stat(path)
            return [int(st.st_mtime), st.st_size]
        except OSError:
            return None

    translator = config.code_fingerprint()
    return {
        "translator": translator,
        "cli": stamp(args.cli),
        "verify": bool(args.verify),
        "constraints": bool(args.constraints),
        "against": os.path.abspath(args.against),
    }


def unchanged_results(args, root, files, run_meta):
    """{relative timeline path: last run's result} for designs whose input did not change.

    A design counts as unchanged when the last run's report in args.outdir has it, its script is
    still there, and none of its files (the .timeline.json, every `<design>.*` file next to it:
    state and mesh files, and its export `<against>/<design>.step`) was written after that run
    began. Everything else the result depends on (this file, the engine, the options) must be the
    same too, or nothing is reused. A report from before 27 Nov has no `run` record: then its own
    time stands in for the start, and this file and the engine must be older than it."""
    path = os.path.join(args.outdir, "rebuild-report.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        written = os.path.getmtime(path)
    except (OSError, ValueError):
        return {}
    meta = data.get("run")
    if meta:
        if any(meta.get(k) != v for k, v in run_meta.items()):
            print(
                f"the last run in {args.outdir} used another translator, engine or options: building all",
                flush=True,
            )
            return {}
        since = meta.get("started") or written
    else:
        newer = [
            p for p in (*config.code_files(), args.cli) if os.path.exists(p) and os.path.getmtime(p) > written
        ]
        if newer or not args.verify:
            return {}
        since = written
    old = {r.get("stem"): r for r in data.get("designs") or [] if r.get("stem")}
    out = {}
    for f in files:
        rel = os.path.relpath(f, root).replace("\\", "/")
        stem = rel[: -len(".timeline.json")]
        r = old.get(stem)
        if r is None or not os.path.exists(os.path.join(args.outdir, stem + ".json")):
            continue
        base = f[: -len(".timeline.json")]
        mine = [f] + glob.glob(glob.escape(base) + ".*") + [os.path.join(args.against, stem + ".step")]
        if any(os.path.exists(p) and os.path.getmtime(p) > since for p in mine):
            continue
        out[rel] = r
    return out


def utf8_output():
    """30 Nov (Windows test): with its output redirected to a file, a Windows Python writes in the
    ANSI code page (cp1252), and a design name outside it ends the run with UnicodeEncodeError.
    The output is UTF-8 everywhere else (macOS, a Windows console, the night loop's logs)."""
    for st in (sys.stdout, sys.stderr):
        if (getattr(st, "encoding", "") or "").lower().replace("-", "") != "utf8" and hasattr(
            st, "reconfigure"
        ):
            st.reconfigure(encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help=".timeline.json file, or a folder with --all")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--all", action="store_true", help="translate every timeline under a folder")
    ap.add_argument("--outdir", default=os.path.join(HOME, "cad", "rebuilt"))
    ap.add_argument("--verify", action="store_true", help="build each script and measure it")
    ap.add_argument("--cli", default=DEFAULT_CLI)
    ap.add_argument(
        "--constraints",
        action="store_true",
        help="also re-apply sketch constraints and dimensions "
        "(parametric sketches, but an over-constrained one fails "
        "the whole script)",
    )
    ap.add_argument("--jobs", type=int, default=1, help="designs translated at the same time (with --all)")
    ap.add_argument(
        "--no-cache",
        action="store_true",
        help="ask the engine every time instead of taking its earlier answers from the disk cache "
        "(F2S_CACHE=<folder> moves the cache, F2S_CACHE=0 turns it off too)",
    )
    ap.add_argument(
        "--against",
        default=os.path.join(HOME, "cad", "fusion-export"),
        help="export tree whose manifest holds Fusion's own volumes",
    )
    ap.add_argument(
        "--verify-timeout",
        type=int,
        default=config.VERIFY_TIMEOUT_S,
        metavar="SECONDS",
        help="longest a build check may take, for the final build and for each step "
        "(default %(default)s). Raise it for big assemblies or a slow machine.",
    )
    ap.add_argument(
        "--no-retry",
        action="store_true",
        help="with --all: do not try designs that timed out again one at a time",
    )
    ap.add_argument(
        "--full",
        action="store_true",
        help="with --all: build every design, also those whose input did not change "
        "since the last run in --outdir",
    )
    ap.add_argument(
        "--no-face-attach",
        action="store_true",
        help="leave sketches on their planes instead of trying each on a face of the model "
        "(the pass takes up to FACE_ATTACH_BUDGET_S engine seconds per design; for quick runs)",
    )
    args = ap.parse_args()
    if args.no_cache:
        cache.disable()
    if args.no_face_attach:
        config.FACE_ATTACH = False

    config.LOCKSTEP_TIMEOUT_S = config.VERIFY_TIMEOUT_S = max(1, args.verify_timeout)

    if args.verify and not os.path.exists(args.cli):
        sys.exit(f"solidcraft-cli not found at {args.cli}")

    if args.all:
        root = os.path.abspath(os.path.expanduser(args.input))
        files = []
        for dp, _d, names in os.walk(root):
            for n in names:
                if n.endswith(".timeline.json"):
                    files.append(os.path.join(dp, n))
        if not files:
            sys.exit(
                "no .timeline.json files under {}\n\n"
                "{}\n"
                "Run the ExtractTimeline script inside Fusion first:\n"
                "  Utilities > ADD-INS > Scripts and Add-Ins > ExtractTimeline > Run\n"
                "It writes one .timeline.json per design to ~/cad/fusion-timeline.".format(
                    root,
                    "That folder does not exist yet."
                    if not os.path.isdir(root)
                    else "That folder exists but is empty.",
                )
            )
        files.sort()

        volumes = fusion_volumes(args.against) if args.verify else {}
        if args.verify:
            print(
                f"{len(volumes)} designs have a Fusion volume to check against\n"
                if volumes
                else f"no export manifest at {args.against} -- builds will be checked for success only,\n"
                "not for correctness. Run ExportAllDesigns in Fusion to enable that.\n"
            )

        reports = []
        started = time.time()
        # Crosslink 2026-11-27: a design whose input did not change since the last run in this
        # outdir (its .timeline.json, its state and mesh files, its export) builds exactly the same,
        # so its result is taken from that run's report. After a pass that fetched states for 8
        # designs this is minutes instead of hours. --full builds everything.
        run_meta = run_fingerprint(args)
        previous = {} if args.full else unchanged_results(args, root, files, run_meta)
        if previous:
            print(
                f"{len(previous)} of {len(files)} designs unchanged since the last run: taken from its report "
                "(--full builds them again)\n",
                flush=True,
            )

        def work(f):
            rel = os.path.relpath(f, root).replace("\\", "/")
            stem = rel[: -len(".timeline.json")]
            out_path = os.path.join(args.outdir, stem + ".json")
            try:
                r = one(
                    f,
                    out_path,
                    args.cli,
                    args.verify,
                    args.constraints,
                    os.path.join(args.against, stem + ".step"),
                )
                # The document's own "path" is its folder, so two designs in one folder share it.
                # Carry the full stem as well, which is what identifies a design everywhere else
                # (the export manifest, the rebuilt scripts, this report).
                r["stem"] = stem
                if args.verify:
                    if volumes:
                        compare_to_fusion(r, stem, volumes)
                    geometry_fallback(f, out_path, r, args.cli, os.path.join(args.against, stem + ".step"))
                print(f"done {stem}", file=sys.stderr, flush=True)
                return rel, stem, r, None
            except Exception as e:
                return rel, stem, None, e

        # Crosslink: the time goes into the engine's own processes, so threads are enough.
        from concurrent.futures import ThreadPoolExecutor

        def work_or_reuse(f):
            rel = os.path.relpath(f, root).replace("\\", "/")
            if rel in previous:
                return rel, rel[: -len(".timeline.json")], previous[rel], None
            return work(f)

        # Designs that other designs of this run link to come first (schema 29): an assembly
        # inserts their saved translation (component.insert_design), so it must be there. Within
        # each group the biggest timelines first, so the longest design does not start last and
        # keep the whole run waiting on it; the results stay in the order of `files`.
        config.LINKED_ROOT = os.path.abspath(args.outdir)
        done = {}
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            for group in link_levels(files, root):
                order = sorted(group, key=lambda i: -os.path.getsize(files[i]))
                done.update(zip(order, pool.map(work_or_reuse, [files[i] for i in order])))
        results = [done[i] for i in range(len(files))]

        # Crosslink 2026-11-21: a build that runs out of time under load (several jobs, a busy
        # machine) usually finishes when the design is built alone. Try those designs again one
        # at a time with twice the time, so a full run needs no manual re-runs.
        def timed_out(r):
            return r is not None and (
                (r.get("verify") or {}).get("error") == "timeout"
                or any(s.get("reason") == "timeout" for s in r.get("steps") or [])
            )

        again = [k for k, (rel, _stem, r, _e) in enumerate(results) if timed_out(r) and rel not in previous]
        if again and args.verify and not args.no_retry:
            config.LOCKSTEP_TIMEOUT_S = config.VERIFY_TIMEOUT_S = 2 * config.VERIFY_TIMEOUT_S
            print(
                f"{len(again)} design(s) ran out of time; trying them again one at a time ({config.VERIFY_TIMEOUT_S} s per build)",
                file=sys.stderr,
                flush=True,
            )
            end_session()
            for k in again:
                rel = results[k][0]
                res = work(os.path.join(root, rel))
                if res[2] is not None:
                    res[2]["retried_alone"] = True
                    if timed_out(res[2]):
                        res[2]["retried_alone"] = "timed out again"
                results[k] = res
            end_session()
        for rel, stem, r, err in results:
            if err is not None:
                print(f"FAIL {rel} - {err}")
                continue
            if args.verify and volumes:
                compare_to_fusion(r, stem, volumes)
            reports.append(r)
            v = r.get("verify") or {}
            vs = ""
            if args.verify:
                if not v.get("ok"):
                    vs = " | BUILD FAILED"
                elif r.get("fidelity") == "exact":
                    vs = " | MATCHES FUSION"
                elif r.get("fidelity") == "exact-with-frozen-steps":
                    vs = " | MATCHES FUSION ({} steps frozen)".format(r.get("steps_frozen"))
                elif r.get("fidelity") == "imported-as-is":
                    vs = " | no history in Fusion: imported as is, matches"
                elif r.get("fidelity") == "partial-but-matching":
                    vs = " | volume matches (partial)"
                elif r.get("fidelity") == "volume-mismatch":
                    vs = " | VOLUME OFF {:.2%}".format(r.get("volume_drift") or 0)
                else:
                    vs = " | built {} bodies".format(v.get("bodies"))
                if v.get("error") == "timeout":
                    vs = " | TIMED OUT (raise --verify-timeout)"
                if r.get("retried_alone"):
                    vs += " (built alone)" if r["retried_alone"] is True else " (alone too)"
                if rel in previous:
                    vs += " (unchanged)"
            print(
                "{:>5.0%}  {:>3}/{:<3} steps  {}{}".format(
                    r["coverage"], r["steps_translated"], r["steps_total"], stem[:48], vs
                )
            )

        os.makedirs(args.outdir, exist_ok=True)
        with open(os.path.join(args.outdir, "rebuild-report.json"), "w", encoding="utf-8") as fh:
            json.dump(
                {"run": dict(run_meta, started=started, jobs=args.jobs), "designs": reports}, fh, indent=2
            )

        # Crosslink 2026-11-15 (evening): what to ask Fusion for in the next extraction. Every
        # step that was not translated, did not build or built something else, and from the
        # first such step on every later step too (a step after a wrong one may only look
        # right). The extractor (schema 22) writes the bodies each listed step made or changed
        # as a STEP file; steps that change no body cost it nothing.
        wanted = {}
        for r in reports:
            if r.get("fidelity") in ("exact", "imported-as-is") or r.get("direct_import"):
                continue
            first = next(
                (
                    k
                    for k, s in enumerate(r["steps"])
                    if s["status"] in ("untranslated", "build-failed", "error")
                    or (s.get("lockstep") and not s["lockstep"]["ok"])
                ),
                None,
            )
            if first is None:
                continue
            idx = [
                s["index"] for s in r["steps"][first:] if s["status"] != "skipped" and s["index"] is not None
            ]
            if idx:
                wanted[r["stem"]] = idx[:STATE_WANTED_CAP]
        with open(os.path.join(args.outdir, "state-wanted.json"), "w", encoding="utf-8") as fh:
            json.dump(wanted, fh, indent=1, ensure_ascii=False)
        print(
            f"\nstates to ask Fusion for: {sum(len(v) for v in wanted.values())} steps in {len(wanted)} designs (state-wanted.json)"
        )

        tot = sum(r["steps_total"] for r in reports)
        got = sum(r["steps_translated"] for r in reports)
        print(
            f"\n{len(reports)} designs, {got}/{tot} timeline steps translated ({(got / tot) if tot else 0:.0%})"
            + (
                f"; engine cache {cache.stats['hit']} hits, {cache.stats['miss']} misses"
                if cache.folder()
                else ""
            )
        )

        checked = [r for r in reports if r.get("fidelity")]
        if checked:
            exact = sum(1 for r in checked if r["fidelity"] == "exact")
            print(
                "\nwith frozen steps: {}, without history (imported as is): {}".format(
                    sum(1 for r in checked if r["fidelity"] == "exact-with-frozen-steps"),
                    sum(1 for r in checked if r["fidelity"] == "imported-as-is"),
                )
            )
            part = sum(1 for r in checked if r["fidelity"] == "partial-but-matching")
            off = sum(1 for r in checked if r["fidelity"] == "volume-mismatch")
            print(
                f"\nchecked against Fusion's own volumes: {exact} faithful, {part} matching but "
                f"partial, {off} wrong"
            )
            geo = [r for r in reports if (r.get("geometry_sc") or {}).get("file")]
            if geo:
                print(
                    "exact geometry saved as <design>.geometry.sc for {} designs that are not right "
                    "with history ({} of them match Fusion's volume)".format(
                        len(geo), sum(1 for r in geo if r["geometry_sc"].get("matches"))
                    )
                )

        alone = [
            r
            for r in reports
            if r.get("retried_alone") and r.get("stem", "") + ".timeline.json" not in previous
        ]
        if alone:
            still = [r for r in alone if r["retried_alone"] is not True]
            print(
                "\n{} design(s) ran out of time with {} jobs and were built again alone{}".format(
                    len(alone),
                    args.jobs,
                    f"; {len(still)} timed out again: raise --verify-timeout ({config.VERIFY_TIMEOUT_S} s now)"
                    if still
                    else "",
                )
            )

        missing = {}
        for r in reports:
            for s in r["steps"]:
                if s["status"] != "translated":
                    missing[s["entity"]] = missing.get(s["entity"], 0) + 1
        if missing:
            print("\nmost common untranslated steps:")
            for k, v in sorted(missing.items(), key=lambda kv: -kv[1])[:12]:
                print(f"  {k:<34} {v}")
        print("\nreport: {}".format(os.path.join(args.outdir, "rebuild-report.json")))
        print(f"readable: {write_run_report(reports, args.outdir)}")
        return 0

    out_path = args.out or os.path.splitext(os.path.splitext(args.input)[0])[0] + ".json"
    r = one(args.input, out_path, args.cli, args.verify, args.constraints)
    print(
        "{}: {}/{} steps translated ({:.0%}), {} commands".format(
            r["design"], r["steps_translated"], r["steps_total"], r["coverage"], r["commands"]
        )
    )
    for s in r["steps"]:
        if s["status"] != "translated":
            print("  {} #{} {} - {}".format(s["status"], s["index"], s["entity"], s.get("reason", "")[:90]))
    if args.verify:
        print("verify:", json.dumps(r.get("verify")))
    print(f"script: {out_path}")
    return 0

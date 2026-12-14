# Target architecture (draft)

Status: agreed 2026-12-14. Written 2026-12-14 after two test designs (7 and 33 timeline
steps) and four fixes on top of upstream `ab6bd5a`.

## Why change the structure

The pipeline itself works and stays: read the timeline in Fusion, translate it feature by feature,
build each step in SolidCraft and compare it with Fusion (lockstep), fall back to Fusion's own state
where a step cannot be rebuilt. What hurts is how the code is laid out:

- **Two files of 3600 lines each.** `timeline_to_solidcraft.py` holds parameters, 28 feature
  handlers, the SolidCraft session, lockstep, body matching, frozen states, grading, the face
  attach pass and the command line. `fusion/ExtractTimeline/ExtractTimeline.py` is the same on the
  Fusion side.
- **Every value can live in two places.** A step record carries bespoke flat fields
  (`distance`, `start_definition`, `profiles`) and the generic reflection dump under `x.props` /
  `x.inputs`. Each handler picks one ad hoc. Example: a hole's target face sat in
  `x.props.extentDefinition.toEntity`; the handler never looked there.
- **No geometry layer.** Plane frames, axes, units and picks are computed inline where they are
  needed. The 90 degree turn of Z-up designs came from one place assuming Fusion's and SolidCraft's
  origin planes have the same axes; nothing else would have caught it.
- **Picks are points, not topology.** Edges and faces travel as points on them. That is right for
  SolidCraft's selection, but a Fusion selection of whole faces (a chamfer on a face loop) arrives as
  one point in the middle of a face and cannot be turned back into its edges.
- **Tests check volumes of invented parts only.** Nothing pins the output for real designs, so a
  change can shift results on a library without any test noticing.

None of the bugs found so far needed a new architecture; all were local. The restructuring is about
making the next fifty fixes cheap and safe, not about rescuing the current ones.

## Goals and non-goals

Goals:

1. One place per concern: reading a record, geometry, one feature group, verification.
2. One normalized view of each step, so handlers never touch raw JSON.
3. Every refactoring step proves itself: the generated scripts stay byte-identical until a step
   is meant to change behavior.
4. Standard library only, Python 3.9+ (as now). The extractor keeps running inside Fusion.
5. The command line of `timeline_to_solidcraft.py` keeps working, so existing runs and docs stay
   valid.

Non-goals for now: reading `.f3d` without Fusion, targets other than SolidCraft, rewriting the
extractor. The extractor gets the same treatment later, once the translator side has settled.

## Layout

```
f2s/
  model/          load a .timeline.json, schema versions, normalized step records
    load.py         read, expand linked sets, disambiguate names, marker
    records.py      dataclasses per feature family (Sketch, Extrude, Hole, EdgeOp, ...)
    values.py       expressions, units (cm -> mm), parameter records, model parameter substitution
  geometry/       pure functions, no SolidCraft, no JSON
    vec.py          dot, cross, normalize, tolerances
    frames.py       Fusion sketch transform -> frame; SolidCraft origin plane frames; same_frame
    planes.py       planes from faces and construction planes, offsets along a normal
    picks.py        points on edges and faces, face -> its edge loop, axis-aligned extents
  translate/      one module per feature group, each handler: (record, Context) -> [commands]
    context.py      typed translation context (names, sketches, frames, components)
    sketch.py       curves, texts, constraints, dimensions, profiles
    extrude.py      extrude, start/extent definitions, press-pull faces
    revolve.py
    holes.py
    edges.py        fillet, chamfer, draft, shell, offset faces
    bodies.py       move, combine, split, remove, copy, scale, mirror
    patterns.py
    primitives.py   box, cylinder, sphere
    structure.py    components, occurrences, carried and untyped steps, frozen states
    registry.py     Fusion type name -> handler
  verify/
    session.py      SolidCraft CLI / MCP session
    lockstep.py     per-step build and comparison
    match.py        pairing Fusion bodies with rebuilt ones, mismatch explanations
    grade.py        design grades, geometry fallback, state-wanted
  pipeline.py     translate one design: parameters, steps, finish structure, attach faces, verify
  cli.py          argument parsing and the library run (jobs, fingerprints, reports)
timeline_to_solidcraft.py   thin entry point, same flags as today
tests/
  unit/           geometry and model functions, no SolidCraft needed
  golden/         the golden cases (invented parts, volumes known in closed form)
  corpus/         regression runner over local real timelines (never committed)
```

Handlers stay functions; the registry stays a dictionary. What changes is their input: a record
such as `Extrude(profiles, distance, start, extent, operation, taper, ...)` built once by
`model.records`, which also decides where each value comes from (flat field or `x.props`) and
reports a missing one with the reason that ends up in the coverage file.

**Revised in phase 3 (2026-12-14).** Measured on the corpus, the flat fields and their
counterparts in `x.props` never disagree (95 extrudes, six paired fields): the flat record is a
curated subset of the reflection, not a second truth. So there is no precedence rule to enforce,
and record classes for every family would wrap fields that are already clean. Phase 3 therefore
does two smaller things: `model.values.prop(step, ...)` and `inp(step, ...)` replace the nested
`.get(...) or {}` chains into `x.props` / `x.inputs`, and `tools/field_inventory.py` lists per
feature type what is recorded flat and what only in the reflection (the hole handler, for example,
never read the flat `to_point` the extractor writes). A record class comes with the first real
rework of a family, starting with the edge operations in phase 5.

## Safety net: byte-identical output

Before any code moves, record a baseline: the `.sc` script and the coverage file of every golden
case and of a local corpus of real timelines (our two test designs plus as many as the archive
gives). `tests/corpus/regress.py` rebuilds them and diffs:

- **script identical** for steps that only move code;
- **coverage identical or better** for steps that change behavior, with the differences listed
  per design and step (`compare_runs.py` style).

Real timelines are design data and stay out of the repository, as `CONTRIBUTING.md` requires. The
runner takes a local folder; the repository only holds the runner and invented golden cases.

## Order of work

| Phase | What | Output |
|---|---|---|
| 0 | Baseline and regression runner; a corpus of 20 to 30 real designs | runner, local baseline |
| 1 | Move code into the package unchanged, entry point stays | scripts identical |
| 2 | Geometry layer: frames, planes, picks out of the handlers | scripts identical |
| 3 | Model layer: accessors for `x.props` / `x.inputs`, field inventory (revised, see above) | scripts identical |
| 4 | Unit tests for geometry and the model accessors | tests |
| 5 | Features on the new base: face-loop edge picks (chamfer, fillet), construction planes and splits, steps that do nothing in Fusion | coverage better, nothing worse |

Phases 1 to 3 change no behavior and can be stopped after any commit. Phase 5 is where the test
designs get their remaining steps.

## Upstream

The fork diverges from `kreuzhofer/fusion-to-solidcraft` with phase 1; upstream changes come over by
hand where they help. The fixes made here are not offered upstream for now.

## Decisions (2026-12-14)

1. No pull requests upstream before the restructuring.
2. Corpus: 20 to 30 mixed designs from the owner's archive, extracted in one run.
3. The extractor is changed only as far as a phase needs it (face loops for phase 5); its own
   restructuring comes later.

# Contributing

This toolkit was built on one real library of 215 designs. Those designs use a small part of what
Fusion can do: mostly sketches, extrudes, fillets, moves and combines; a loft here and there, a few
sweeps, one T-spline form. Your library will use features this one never did. Every feature the
translator learns makes the tool better for the next person, and the most useful contribution is
exactly that: one more Fusion feature translated, with a test that proves it.

You are welcome to do the work with an AI agent. [`AGENTS.md`](AGENTS.md) describes how an agent runs
a migration and finds what is missing; this file describes how a fix is made and sent back. Code
written with an agent is welcome like any other: say so in the pull request, and stand behind it as
you would behind your own. Whether you send anything back at all is up to you.

## Find what is missing

After a run, every untranslated step has a reason in `rebuild-report.json` and in the design's
`.coverage.json` (`AGENTS.md` has a short script that counts them). The ones to look for:

| Reason | What it means | Where to fix |
|---|---|---|
| `no mapping for <Feature> yet` | the translator has no handler for this Fusion feature | the translator (below) |
| `no face geometry captured`, `move has no recorded bodies`, `timeline has no feature data …` | the extractor did not record what the step needs | `fusion/ExtractTimeline/ExtractTimeline.py` |
| `build-failed` with SolidCraft's message | the command was written but SolidCraft refused it | the handler's parameters, or SolidCraft itself |
| `first_divergence` on a translated step | it builds, but the body differs from Fusion's | the handler: a pick, a direction, an extent |

At the time of writing, these Fusion features have no handler and are taken from Fusion as frozen
states instead: loft, sweep, pipe, thread, coil, rib, web, emboss, sheet metal (flange, unfold,
refold), path pattern, form (T-spline), delete face, extend, trim, stitch, the mesh operations, joints.
Any of them is a good first contribution.

## Add a handler

The translator is `timeline_to_solidcraft.py`. Each Fusion feature type maps to one function in
`HANDLERS`:

    def emit_shell(step, out, ctx):
        pts = _opened_faces(step, ctx) or step.get("face_points") or []
        t = expr(step.get("thickness"))
        if not t:
            raise Skip("no thickness expression")
        out.append({"command": "solid.shell", "params": {"faces": pts, "thickness": t,
                                                         "direction": "inside"}})
        return {"faces": len(pts)}

- `step` is the step's record from the `.timeline.json`. `step["x"]` (via `_x(step)`) holds what
  the extractor read from Fusion: `props` (the feature's properties), `inputs` (what it works on,
  read with the timeline rolled back to just before it), `bodies` and `faces` (what it made). Look
  at a few real records of the feature before writing anything.
- `out` is the list of SolidCraft commands built so far. Append the commands for this step.
- `ctx` carries what earlier steps left: body names, sketches, profiles. Helpers such as
  `sc_bodies`, `expr`, `_body_names` and `_unwrap` turn Fusion's records into SolidCraft's terms.
- Raise `Skip("why")` when the step cannot be translated. Commands already appended are removed,
  the reason lands in the report, and a frozen state can stand in. Never translate a step halfway
  or guess a value: a wrong step is worse than an honest gap.
- Return a small dict for the report (`bodies`, `faces`, …).
- Edges and faces are picked by points on the geometry, as Fusion recorded them before the step,
  not by Fusion's internal names. SolidCraft selects the same way.

Register it in `HANDLERS` under Fusion's type name (`"LoftFeature": emit_loft`).

**SolidCraft's commands:** `solidcraft-cli commands` lists them with their parameters;
`solidcraft-cli exec <command> '<json>'` runs one; `solidcraft-cli run script.json
--param-check strict` checks a whole script against each command's contract. If SolidCraft cannot do
what the feature does, the frozen state is the right answer, and an issue in
[SolidCraft](https://github.com/tangency-labs/solidcraft) may be the better contribution.

**If the data is missing:** change `feature_extra` / `feature_inputs` in `ExtractTimeline.py`
(`X_INPUT_NAMES` lists the inputs read before a step) and raise `SCHEMA`. Teach `still_current` which
designs the new schema concerns, so a run reads only those again, not the whole hub.

## Prove it

1. **A golden case.** `tests/golden/run_golden.py` builds invented parts whose volume is known in closed
   form and compares the result. Add a case for your feature: write its timeline the way the
   extractor emits it (copy the shape of a real record, with invented numbers), and compute the
   expected volume by hand. Use a shape from geometry, never a design of your own.
   The negative control uses `LoftFeature` as the example of a feature without a mapping; if you
   add loft, give the control another unmapped type.
2. **The suite passes:** `python3 tests/golden/run_golden.py` ends with `all golden cases pass`.
3. **Your library gets better, nothing gets worse.** Run the translator before and after the change
   into separate folders and compare:

       python3 compare_runs.py before/rebuild-report.json after/rebuild-report.json

   Put the counts in the pull request (designs per grade before and after, steps translated). Not
   the names.

## Send it

- One feature or one cause per pull request, with a line in `CHANGES.md`.
- **No design data.** No timelines, reports, coverage files, STEP, F3D, STL or screenshots of your
  designs, and no design, project or hub names, in the code, the tests, the commit messages or the
  pull request. `.gitignore` keeps the outputs out; check `git status` before you commit anyway.
- Say which Fusion and SolidCraft versions you tested with, and on which system.
- Contributions are under the Apache License 2.0, like the rest of the repository (see `LICENSE`
  and `NOTICE`).

Not sure whether something is a bug in the translator, the extractor or SolidCraft? Open an issue
with the reason text, the feature type and the counts, and an invented example if you can make one.

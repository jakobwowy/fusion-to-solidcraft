# Guide for AI agents: run a Fusion to SolidCraft migration

This file is for a coding agent (Claude Code, Codex, or any agent that can use a terminal) that has
been asked to move someone's Fusion 360 designs to SolidCraft with this toolkit. The agent drives the
process; the person at the machine does what only they can do in Fusion.

A capable model makes a real difference here: the hard part is not running the scripts but reading
why a design does not match and fixing the translator. Use the strongest model your plan gives you
(for example Claude Opus or GPT-6.2 Astra).

Read [`README.md`](README.md) first. It describes every step, setting and output; this guide says
how to drive those steps, where to stop and ask, and how to improve the result on a library this
toolkit has never seen. To change the translator, follow [`CONTRIBUTING.md`](CONTRIBUTING.md).

## Who does what

| The person | The agent |
|---|---|
| signs in to Fusion with the account that owns the designs, makes that hub the active one | checks the prerequisites (Python, `solidcraft-cli`, disk space, memory) and reports what is missing |
| agrees before anything is installed, and confirms `install.py` ran (or runs it) | runs `install.py`, the night loop, the translator, `next_pass.py`, `compare_runs.py`, the golden suite |
| starts InventoryHub and ExportAllDesigns in Fusion (Utilities → Add-Ins → Scripts and Add-Ins) | reads every output and explains it in plain words |
| quits Fusion when the loop needs it closed; keeps the machine awake | watches the loop's log and memory, restarts the loop when it stopped |
| decides what counts as good enough, and whether a fix goes back upstream | groups the designs that do not match by cause, fixes causes in the translator, measures every fix |

Ask the person before you install anything, start a run of more than about an hour, delete or move
any file under `~/cad`, or share anything outside the machine.

## Rules

- **Fusion is read only.** The scripts never save a design. Do not change them so they do, and do
  not edit designs in Fusion yourself.
- **Never delete the backup** (`~/cad/fusion-export`). It is the person's safety net.
- **Design data stays private.** Timelines, reports, coverage files and design names describe the
  person's work. They do not go into commits, issues, pull requests or chats outside this machine.
  Use counts and invented examples instead (`compare_runs.py` prints numbers, not names, unless
  `--names`). `.gitignore` keeps the outputs out of git: keep it that way.
- **A match is measured, not assumed.** Never loosen a tolerance, skip a check or relabel a grade to
  make a number look better. If a design cannot be rebuilt, the honest grades are there for that.
- **Long runs belong to the machine, not to your session.** The night loop runs for hours. Start it
  in its own terminal (or ask the person to), not as a child of your session, so it survives your
  session ending or being stopped. Then read its log.

## The run, step by step

Commands are for macOS; on Windows type `py` instead of `python3`.

### 0. Prerequisites and install
- `python3 --version` (3.9 or newer), `solidcraft-cli --version` (tested with 0.41.0; the translator
  finds it inside the app on macOS and in the usual Windows folders, otherwise set `SOLIDCRAFT_CLI`).
- Free disk: about 60 MB per design. Memory: Fusion grows while it extracts; with less than 64 GB
  of RAM plan `--mem-cap` for the loop (README step 0).
- `python3 tests/golden/run_golden.py` must end with `all golden cases pass`. If it does not, the
  SolidCraft version differs from the one this toolkit was tested with: report that first.
- With the person's go: Fusion started once, then `python3 install.py --addin`.

### 1. Inventory
The person runs **InventoryHub** (try `LIMIT = 5` first on a big hub, then `0`). Read
`~/cad/fusion-inventory/inventory-summary.txt` and tell the person, in a few lines: how many designs,
how many per bucket, how many have real Fusion work, how many assemblies and big ones. That sets the
expectation: `geometry-only` designs come over as exact shapes without history, by nature.

### 2. Backup
The person runs **ExportAllDesigns**. Check `~/cad/fusion-export/backup-log.txt`: as many exported as
the inventory has designs, `failed 0`. Designs with no solid body have an empty STEP; their F3D is the
copy. Suggest a second copy of the folder elsewhere.

### 3 to 5. Extract, convert, improve (the night loop)
Ask the person to quit Fusion, then start in a separate terminal:

    caffeinate -i python3 -I fusion/nightloop.py      # macOS; Windows: py -I fusion\nightloop.py

The loop extracts every design, translates, plans the next pass and fetches the frozen states the
translator asks for, until `done: the translator needs nothing more from Fusion`. Watch
`~/cad/work/_nightloop.log`:

| In the log | What to do |
|---|---|
| Fusion restarted for memory | normal |
| `two rounds without progress` | one design cannot be read further: find it in `~/cad/fusion-timeline/status.txt`, look at its `.timeline.json` (`states_pending`, errors); more memory (`--mem-cap`) or leave it as it is |
| the loop is gone, no `done` line | start it again; everything is resumable |
| `done: …` | go on with "Reading the result" |

The first full extraction of about 200 designs takes 3 to 7 hours, the passes after it can take a
day for big assemblies. You do not need to stay in the session meanwhile.

## Reading the result

`~/cad/fusion-rebuild/rebuild-report.json` has one record per design; the translator's last lines
count the grades (README step 4). Report them to the person like this:

- **exact** and **exact with frozen steps**: the design keeps its history in SolidCraft.
- **imported as is**: no history in Fusion either; the exact shape.
- **partial but matching**, **volume mismatch**, no grade: the rebuild is not yet the design. Its
  `<design>.geometry.sc` holds Fusion's final shape as it is, so nothing is lost meanwhile.

Then find out why the rest does not match. Every step of every design has a `status` and a `reason`
in the report (`.coverage.json` has the same per design), and `first_divergence` names the step where
a rebuild first differs from Fusion. Count the causes:

    python3 - <<'EOF'
    import json, collections, os
    rep = json.load(open(os.path.expanduser("~/cad/fusion-rebuild/rebuild-report.json")))
    why = collections.Counter()
    for d in rep["designs"]:
        for s in d.get("steps", []):
            if s.get("status") not in ("translated", "frozen", "carried"):
                why[(s.get("status"), (s.get("reason") or "")[:70])] += 1
    for (st, r), n in why.most_common(20):
        print(n, st, r)
    EOF

`no mapping for <Feature> yet` means the translator has no handler for that Fusion feature: that is
a contribution (see below). Other reasons point at data the extractor did not capture, a SolidCraft
command that refuses, or a body that differs after the step.

## Improving the result on a new library

Work in rounds, the biggest cause first:

1. Pick the cause that affects the most designs that do not match yet.
2. Decide which kind of fix it needs:
   - **The translator learns the step** (minutes): a new or better handler. See `CONTRIBUTING.md`.
   - **Fusion has to tell more** (an extraction pass, hours): the data the step needs is not in the
     timeline. Change `ExtractTimeline` and raise its `SCHEMA` so only the concerned designs are read
     again (`still_current` says what each schema changed); ask the person before such a pass.
   - **Freeze it**: if neither is possible, the step's result is taken from Fusion and the steps
     around it stay editable. `next_pass.py` and the loop do this by themselves.
3. Run `python3 tests/golden/run_golden.py`. Then run the translator again into the same `--outdir` (it
   rebuilds only what changed) and compare with the run before:

       python3 compare_runs.py <old rebuild-report.json> ~/cad/fusion-rebuild/rebuild-report.json

   A fix counts when designs get better and none gets worse. If one gets worse, understand why
   before you go on.
4. Tell the person what changed, in numbers, and start the next round.

Stop when the remaining causes are single designs, or when the person says the result is good
enough. Fusion has hundreds of features and every library uses a different handful of them; a
library will always hit something the last one did not.

## Giving fixes back

A handler for a feature that was missing helps everyone whose designs use it. If the person agrees,
prepare a pull request as described in [`CONTRIBUTING.md`](CONTRIBUTING.md): a golden case with an
invented shape, the before and after counts of their library (numbers only), and no design data.
Whether to send it is the person's decision.

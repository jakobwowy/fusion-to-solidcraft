# Tests

Four checks, in this order. A change that only moves or restructures code must pass all three
with no difference; a change that alters behavior must pass the first three and may change the
fourth only for the better.

1. **Static check.** `ruff check f2s timeline_to_solidcraft.py tests` (rules in `ruff.toml`:
   pyflakes, import order, pyupgrade). Catches names that a move left undefined, which matters
   for code the corpus never runs.
2. **Unit tests.** `python3 -m unittest discover -s tests/unit` covers the geometry helpers, the
   model accessors and the pure helpers of the handlers (extrude start, hole positions and ends).
   No SolidCraft needed, runs in milliseconds.
3. **Golden cases.** `python3 tests/golden/run_golden.py` builds invented parts whose volume (and
   for some the bounding box) is known in closed form. Must end with `all golden cases pass`.
   Every fix adds a case that fails without it.
4. **Corpus.** `tests/corpus/regress.py` translates a local folder of real timelines and
   compares two runs:

       python3 tests/corpus/regress.py run CORPUS OUT_BEFORE      # on the commit before
       python3 tests/corpus/regress.py run CORPUS OUT_AFTER       # on the change
       python3 tests/corpus/regress.py diff OUT_BEFORE OUT_AFTER

   For a change to one part of the translator, run only the designs it can touch, with what they
   link: `run CORPUS OUT --entity ShellFeature`, `--script-has plane.anchor --base OUT_BEFORE`
   or `--design NAME` (options add up; `diff` then compares only that part). Minutes instead of
   half an hour; the whole corpus before a migration is closed.

   Exit 0: every script identical. Exit 1: scripts changed, no design worse. Exit 2: a design got
   worse or went missing. The corpus is design data and stays out of this repository; export the
   intermediate states for it (`next_pass.py`) so the frozen-state path is exercised too.

Note the SolidCraft version with a baseline: a new engine can change the scripts by itself.

# SPDX-License-Identifier: Apache-2.0
"""Settings and limits, and where solidcraft-cli is."""

import os
import shutil

HOME = os.path.expanduser("~")


def find_cli():
    """Locate solidcraft-cli: $SOLIDCRAFT_CLI, PATH, a local cargo build, a portable unzip, then the
    places SolidCraft's installers use on macOS and Windows."""
    env = os.environ.get("SOLIDCRAFT_CLI")
    if env and os.path.exists(env):
        return env
    exe = "solidcraft-cli.exe" if os.name == "nt" else "solidcraft-cli"
    found = shutil.which(exe) or shutil.which("solidcraft-cli")
    if found:
        return found
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the repository root
    for rel in ("../../target/release", "../../target/debug"):
        p = os.path.join(here, rel, exe)
        if os.path.exists(p):
            return os.path.abspath(p)
    import glob

    for p in sorted(
        glob.glob(os.path.join(os.path.expanduser("~"), "tools", "solidcraft", "*", exe)), reverse=True
    ):
        return p
    # where the SolidCraft installers put it
    if os.name == "nt":
        roots = [os.environ.get(k) for k in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)")]
        pats = [os.path.join(r, "Programs", "*olid*raft*", exe) for r in roots if r]
        pats += [os.path.join(r, "*olid*raft*", exe) for r in roots if r]
        pats += [os.path.join(r, "*olid*raft*", "*", exe) for r in roots if r]
    else:
        pats = [
            "/Applications/SolidCraft*.app/Contents/MacOS/" + exe,
            os.path.expanduser("~/Applications/SolidCraft*.app/Contents/MacOS/") + exe,
            "/opt/homebrew/bin/" + exe,
            "/usr/local/bin/" + exe,
        ]
    for pat in pats:
        hits = sorted(glob.glob(pat), reverse=True)
        if hits:
            return hits[0]
    return exe  # let the OS report it, with a name the user recognises


DEFAULT_CLI = find_cli()


SPLINE_POINTS = 33  # fit points drawn per spline (the timeline holds up to 400 samples)
LOCKSTEP_TIMEOUT_S = 300  # one build of the script so far (the step-by-step check)
VERIFY_TIMEOUT_S = 300  # the final build of the whole script; both set by --verify-timeout
# 16 Dec: a fillet or chamfer the kernel cannot build is left out instead of frozen when it
# changes each body's volume in Fusion by less than this many percent (see _omit_cosmetic).
# 18 Dec: 1 -> 3 (Jakob): on small parts a chamfer of 0.3 to 0.8 mm is 2 % (BeltTension Fase1)
COSMETIC_OMIT_PCT = float(os.environ.get("CROSSLINK_COSMETIC_OMIT_PCT", "3.0"))
IMPORT_VOLUME_TOL = 5e-3  # pairing a body straight out of Fusion's state file


# Fit points per curved piece of a letter outline. 17 instead of 9 changed no letter's volume
# on a business card design and made the build several times slower.
TEXT_SPLINE_POINTS = 9

# Two bodies count as the same when their volumes differ by no more than 0.2 %, or by this
# much for very small bodies: a 2 mm3 letter is 0.5 % off at a 0.01 mm3 difference.
BODY_VOLUME_FLOOR_MM3 = 0.02
SURFACE_TOL_MM = 1e-3  # pairing: volume allowed off by this depth over the body's surface (thin bodies)
# A Fusion body smaller than this is a drawing artefact: VentilMotor's Körper3 (0.0064 mm3) is
# extruded from a 0.0002 mm2 gap where a spline almost meets a line. SolidCraft 0.64 closes such
# gaps, so the region and its body no longer exist; nothing real is that small.
ARTEFACT_BODY_MM3 = 0.01
LOCKSTEP_FAST_BODIES = 150  # from this many bodies on, a check measures only what changed
LOCKSTEP_SNAPS = 4


# Where linked designs' translations are looked for: the run's outdir (set by the CLI). A linked
# placement whose design is translated there becomes component.insert_design of its .sc.
LINKED_ROOT = None


USE_SESSION = os.environ.get("CROSSLINK_SESSION", "1") != "0"
# 15 Dec: the session saves its design (with SolidCraft's geometry cache) at a refusal; a build
# from such a checkpoint costs about a second where the script from nothing cost a minute.
# CHECKPOINTS_KEEP: how many saved states a translation thread keeps. FULL_ON_REFUSAL=1 goes back
# to building the whole script from nothing whenever the session refuses a command.
CHECKPOINTS_KEEP = 6
FULL_ON_REFUSAL = os.environ.get("CROSSLINK_FULL_ON_REFUSAL", "0") == "1"
READ_ONLY = ("sketch.inspect", "document.", "inspect.", "model.")
QUIET_COMMANDS = ("sketch.", "parameters.add", "component.create")  # change no body by themselves


# ---------------------------------------------------------------------------
# sketches on faces
# ---------------------------------------------------------------------------
# Crosslink 2026-11-18: a sketch drawn on a face came across as a plane fixed in space (its
# frame), so the model was right but did not behave like Fusion's: make the coin thicker and
# the logo stays behind inside it. SolidCraft can attach a sketch to a face
# (`sketch.create {plane: {face: point}}`); the attached sketch then has the face's own axes,
# and `plane.anchor.x_axis` / `plane.anchor.coordinates` turn and move it back to the frame the
# sketch was drawn in. Done as a pass over the finished script: each sketch with a frame is
# tried, and the script is only kept when it builds the same bodies as before.
FACE_ATTACH = True
FACE_ATTACH_BUDGET_S = 150
FACE_ATTACH_MAX = 30


# Volume on curved faces is measured from a tessellation; a plain cylinder reads 1.1e-4 under
# analytic, so this sits above that floor and far below anything a real mistranslation costs.
REBUILD_TOL = 1e-3

# Most steps per design the next extraction is asked to write a state for.
STATE_WANTED_CAP = 150


# Grades whose .sc is the design as Fusion has it (with history, or as exact geometry).
GOOD_GRADES = ("exact", "exact-with-frozen-steps", "partial-but-matching", "imported-as-is")
GEOMETRY_TOL = 5e-3  # a STEP import measured by the other kernel (see IMPORT_VOLUME_TOL)


def code_files():
    """Every file the translator's results depend on: the entry script and the f2s package."""
    pkg = os.path.dirname(os.path.abspath(__file__))
    files = [os.path.join(os.path.dirname(pkg), "timeline_to_solidcraft.py")]
    for d, _, names in os.walk(pkg):
        files += [os.path.join(d, n) for n in names if n.endswith(".py")]
    return sorted(files)


def code_fingerprint():
    """One hash over code_files(), so a change in any module starts a full run."""
    import hashlib

    h = hashlib.sha256()
    for p in code_files():
        h.update(
            os.path.relpath(p, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            .replace("\\", "/")
            .encode("utf-8")
        )
        with open(p, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()

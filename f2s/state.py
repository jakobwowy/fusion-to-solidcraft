# SPDX-License-Identifier: Apache-2.0
"""Per-thread state shared by the translation and the checks (keyed by thread id)."""

# 20 Nov: bodies that came in from one of Fusion's state files are Fusion's geometry, but the two
# kernels measure them apart (an IO shield in an assembly: same extent, 1510.3 against 1506.2 mm3,
# 0.27 %). When such a body is first paired, the difference is written down per rebuilt body name;
# later checks subtract it, so a step that really changes the body is still held to the strict
# limit. Thread id -> {rebuilt body name: SolidCraft volume minus Fusion volume}.
vol_offset = {}


# 16 Dec: what a cosmetic fillet or chamfer left out (it failed in SolidCraft's kernel) changes
# in a body: thread id -> {rebuilt body name: SolidCraft volume minus Fusion volume}. Later checks
# allow for it as for vol_offset; the final comparison is made with and without it.
omit_offset = {}

# 17 Dec: what such a left-out feature changes in a body's box (a 0.5 mm chamfer on an outer edge
# takes 0.354 mm off the extent): thread id -> {rebuilt body name: ([dx, dy, dz] of the box's
# min corner, [dx, dy, dz] of its max corner) as Fusion moved them}. Without it the body left
# without the feature never paired again, and every later step of the design fell with it.
omit_extent = {}

# 17 Dec: a copy of such a body (a mirror, a further placement, a pasted body) lacks the feature
# too, but its box may lie turned: thread id -> {rebuilt body name: mm its box may be off in any
# direction}. Given when a body new in a step has the very volume and faces of one with a
# left-out feature (f2s.pipeline._inherit_omissions).
omit_extent_tol = {}

lockstep_timeline = {}  # thread id -> SolidCraft's timeline of the last successful build
lockstep_snaps = {}  # thread id -> the last builds: [(commands, bodies as measured, features per body)]
lockstep_stats = {}  # thread id -> {"full": n, "fast": n, "measured": bodies measured on the fast path}
lockstep_sessions = {}  # thread id -> Session
lockstep_checkpoints = {}  # thread id -> Checkpoints (saved states of the session, outlive it)


# 3 Dec: a body SolidCraft refuses to import from Fusion's state file. In one assembly Fusion's
# STEP export of a thin contact strip had a shell that is not closed (68 edges each used by four
# faces); SolidCraft left it out ("solid 'Body1': not imported: ... edge loop ... is not
# connected"), 2,399 of 2,400 bodies came in, and since no state could pair up after that, every
# later frozen state was refused too. Such a body is now written down when its state is taken
# and left out of every later comparison: the rest of Fusion's state is still used.
# Thread id -> [(Fusion body name, _sig)] of the bodies lost that way.
import_lost = {}

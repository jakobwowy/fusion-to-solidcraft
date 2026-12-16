# SPDX-License-Identifier: Apache-2.0
"""Removing rebuilt bodies from a script (16 Dec).

A body that later takes the name of a removed one is left behind by an occurrence.move in
SolidCraft: in MFT-Table-SchulladenFrontenGriffFrässung the end stop of a second VacuumPod came
in as "Körper1 (8)", the name of a leftover removed one step earlier, and stayed 50 mm below
where the move put the rest of its component. So every body leaves under a name of its own.
"""


def remove_commands(bodies, why):
    """Script lines that rename each body to "<why> #k" and then remove them all."""
    cmds, tombs = [], []
    for k, name in enumerate(bodies):
        tomb = "{} #{}".format(why, k)
        cmds.append({"command": "body.rename", "params": {"body": name, "name": tomb}})
        tombs.append(tomb)
    if tombs:
        cmds.append({"command": "solid.remove", "params": {"bodies": tombs}})
    return cmds

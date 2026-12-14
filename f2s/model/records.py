# SPDX-License-Identifier: Apache-2.0
"""Records: one normalized view of a feature family, built once from a timeline step.

A family gets a record when it is reworked (see docs/architecture.md, phase 3). The record says
where each value comes from, so a handler never digs in the raw step.
"""

from dataclasses import dataclass
from typing import Optional

from f2s.model.values import expr, prop


@dataclass(frozen=True)
class EdgeSet:
    """One edge set of a fillet or chamfer: its own edges and sizes.

    points        a point on each edge, world millimetres (read with the timeline rolled back)
    size          radius (fillet) or first distance (chamfer), as an expression
    size2         chamfer: second distance, along the other face
    angle         chamfer: angle from the first face, with `size` as the distance
    tangent_chain Fusion's isTangentChain; None when not recorded
    from_faces    how many whole faces Fusion selected; their edges are in `points`
    """

    points: list[list]
    size: Optional[str] = None
    size2: Optional[str] = None
    angle: Optional[str] = None
    tangent_chain: Optional[bool] = None
    from_faces: int = 0
    kind: str = ""


def edge_sets(step, size_keys):
    """The step's edge sets, each with its own size.

    The flat `edge_sets` (one record per set, written by the extractor) are the source; a step
    without them falls back to the flat `edge_points` as one set with the step's own size. The
    tangent-chain flag comes from the set record (schema 28) or from `x.props.edgeSets`, whose
    items are in the same order as the extractor's sets.
    """
    sets = step.get("edge_sets")
    if sets:
        reflected = (prop(step, "edgeSets") or {}).get("items") or []
        out = []
        for i, s in enumerate(sets):
            if not s.get("edge_points"):
                continue
            tc = s.get("tangent_chain")
            if tc is None and i < len(reflected) and len(reflected) == len(sets):
                tc = (reflected[i] or {}).get("isTangentChain")
            out.append(
                EdgeSet(
                    points=s["edge_points"],
                    size=next((expr(s.get(k)) for k in size_keys if s.get(k)), None),
                    size2=expr(s.get("distance2")),
                    angle=expr(s.get("angle")),
                    tangent_chain=tc if isinstance(tc, bool) else None,
                    from_faces=int(s.get("from_faces") or 0),
                    kind=s.get("kind") or "",
                )
            )
        return out
    pts = step.get("edge_points")
    if pts:
        return [EdgeSet(points=pts, size=next((expr(step.get(k)) for k in size_keys if step.get(k)), None))]
    return []

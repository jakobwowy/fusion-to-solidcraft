# SPDX-License-Identifier: Apache-2.0
"""Where things are on recorded geometry: points on faces and edges, extents along an axis."""


def range_along_axis(pos, u, k, boxes):
    """(lo, hi): how far the boxes reach from pos along the axis-aligned direction u.

    k is the index of u's axis (u is +/- that unit vector); each box is [[min], [max]] in world
    millimetres. None when there are no boxes.
    """
    lo = hi = None
    for box in boxes:
        for c in (box[0][k], box[1][k]):
            t = (c - pos[k]) * u[k]
            lo = t if lo is None else min(lo, t)
            hi = t if hi is None else max(hi, t)
    return None if lo is None else (lo, hi)

# SPDX-License-Identifier: Apache-2.0
"""Sketch frames and origin planes, axes and planes out of Fusion's records."""

from f2s.geometry.vec import cross

ORIGIN_PLANES = {"XY", "XZ", "YZ"}

# The origin planes expressed as frames, so a sketch's plane can be reasoned about uniformly.
# These are SolidCraft's frames, measured with solidcraft-cli 0.44.1: a rectangle drawn at
# sketch (10..20, 1..3) on "XZ" lands at world x 10..20, z -3..-1, so its y axis is -Z.
PLANE_FRAMES = {
    "XY": {"origin": [0, 0, 0], "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]},
    "XZ": {"origin": [0, 0, 0], "x_dir": [1, 0, 0], "y_dir": [0, 0, -1]},
    "YZ": {"origin": [0, 0, 0], "x_dir": [0, 1, 0], "y_dir": [0, 0, 1]},
}


# ---------------------------------------------------------------------------
# sketches
# ---------------------------------------------------------------------------


def frame_normal(frame):
    """The plane normal of a frame: x_dir x y_dir (SolidCraft extrudes and offsets along it)."""
    return cross(frame["x_dir"], frame["y_dir"])


def to_world(frame, q):
    """A sketch point [u, v] in world coordinates."""
    return [frame["origin"][k] + q[0] * frame["x_dir"][k] + q[1] * frame["y_dir"][k] for k in range(3)]


def plane_frame(sk):
    """Rebuild a sketch's plane from its own coordinate frame.

    Most sketches in real designs sit on construction planes or faces rather than on XY/XZ/YZ,
    and their identity cannot be carried across. Their *frame* can: Fusion's sketch transform is
    sketch space to model space, so its axes and origin define the plane directly, and the target
    accepts a plane given that way. This is what rescues the majority of real sketches.

    Fusion's matrix is row-major with the translation in the last column, and its lengths are in
    centimetres.
    """
    t = sk.get("transform")
    if not t or len(t) < 12:
        return None
    x_dir = [t[0], t[4], t[8]]
    y_dir = [t[1], t[5], t[9]]
    origin = [t[3] * 10.0, t[7] * 10.0, t[11] * 10.0]
    # A degenerate frame would silently place the sketch somewhere arbitrary.
    for v in (x_dir, y_dir):
        if sum(c * c for c in v) < 0.5:
            return None
    return {
        "origin": [round(c, 9) for c in origin],
        "x_dir": [round(c, 9) for c in x_dir],
        "y_dir": [round(c, 9) for c in y_dir],
    }


def _same_frame(a, b, tol=1e-6):
    return all(abs(u - v) <= tol for k in ("origin", "x_dir", "y_dir") for u, v in zip(a[k], b[k]))


def world_axis(axis):
    """Name the world axis a revolve turns about, or None if it is not one of them.

    Only X, Y and Z through the origin can be named. A parallel axis offset from the origin is
    a different axis entirely, so it has to be refused rather than rounded to the nearest name --
    the earlier version guessed "x" unconditionally, which silently produced the wrong solid.
    """
    if not axis or not axis.get("start") or not axis.get("end"):
        return None
    s, e = axis["start"], axis["end"]
    d = [e[i] - s[i] for i in range(3)]
    length = sum(c * c for c in d) ** 0.5
    if length < 1e-9:
        return None
    d = [c / length for c in d]
    for i, name in enumerate("XYZ"):
        if abs(abs(d[i]) - 1.0) > 1e-6:
            continue
        # Aligned with this axis; it must also pass through the origin to *be* that axis.
        off = [s[j] for j in range(3) if j != i]
        if max(abs(v) for v in off) <= 1e-6:
            return name
        return None
    return None


def axis_lies_in(frame, name):
    """Is world axis `name` contained in this sketch plane?

    A revolve turns a profile about an axis in its own plane; naming an axis that merely exists
    in the world gets the right-sounding answer and the wrong solid, which the engine then
    rejects with "the Y axis does not lie in the sketch plane".
    """
    if not frame:
        return True  # unknown plane: let the engine judge it rather than refuse wrongly
    i = "XYZ".index(name)
    d = [1.0 if j == i else 0.0 for j in range(3)]
    x, y, o = frame["x_dir"], frame["y_dir"], frame["origin"]
    # Plane normal, then: the direction must be perpendicular to it and the origin must be on it.
    n = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    if abs(sum(n[k] * d[k] for k in range(3))) > 1e-6:
        return False
    return abs(sum(n[k] * o[k] for k in range(3))) <= 1e-6


def _plane_of(v):
    """{origin, normal} out of a described construction plane or planar face."""
    if isinstance(v, dict) and v.get("_") == "construction_plane" and v.get("origin") and v.get("normal"):
        return {"origin": v["origin"], "normal": v["normal"]}
    if isinstance(v, dict) and v.get("_") == "face":
        sf = v["face"].get("surface") or {}
        if sf.get("type") == "Plane" and sf.get("origin") and sf.get("normal"):
            return {"origin": sf["origin"], "normal": sf["normal"]}
    return None

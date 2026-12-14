# SPDX-License-Identifier: Apache-2.0
"""Box, cylinder, sphere."""

from f2s.errors import Skip
from f2s.model.values import _x
from f2s.translate.context import _new_or_join


def emit_box(step, out, ctx):
    x = _x(step)
    planes = [f["surface"] for f in x.get("faces") or [] if f["surface"].get("type") == "Plane"]
    if (
        len(planes) != len(x.get("faces") or [])
        or x.get("face_count") not in (5, 6)
        or len(planes) != x.get("face_count")
    ):
        raise Skip("box faces are not the 5 or 6 planes of a plain box")
    lo, hi = [None] * 3, [None] * 3
    for pl in planes:
        n = pl["normal"]
        k = max(range(3), key=lambda i: abs(n[i]))
        if abs(abs(n[k]) - 1.0) > 1e-9:
            raise Skip("box is turned against the world axes")
        v = pl["origin"][k]
        lo[k] = v if lo[k] is None else min(lo[k], v)
        hi[k] = v if hi[k] is None else max(hi[k], v)
    op = _new_or_join(step, ctx)
    if any(a is None for a in lo) or any(hi[k] - lo[k] < 1e-9 for k in range(3)):
        # a joined box loses the face it shares; the body it made tells the rest only when new
        bodies = x.get("bodies") or []
        if op != "new" or len(bodies) != 1 or not bodies[0].get("bbox_mm"):
            raise Skip("box extent cannot be read from its faces")
        lo, hi = bodies[0]["bbox_mm"]
    size = [round(hi[k] - lo[k], 9) for k in range(3)]
    out.append(
        {
            "command": "solid.box",
            "params": {
                "length": f"{size[0]} mm",
                "width": f"{size[1]} mm",
                "height": f"{size[2]} mm",
                "corner": [round(v, 9) for v in lo],
                "operation": op,
            },
        }
    )
    return {"size_mm": size, "operation": op}


def emit_cylinder(step, out, ctx):
    x = _x(step)
    faces = [f["surface"] for f in x.get("faces") or []]
    cyl = [f for f in faces if f.get("type") == "Cylinder"]
    planes = [f for f in faces if f.get("type") == "Plane"]
    if len(cyl) != 1 or len(faces) != x.get("face_count"):
        raise Skip("cylinder faces are not one wall with its caps")
    o, a, r = cyl[0]["origin"], cyl[0]["axis"], cyl[0]["radius_mm"]
    if len(planes) == 2 and x.get("face_count") == 3:
        t = sorted(sum((pl["origin"][k] - o[k]) * a[k] for k in range(3)) for pl in planes)
    else:
        # Joined to another body, a cap is swallowed. The wall still spans the full height
        # when the cylinder stands along a world axis: read it from the wall's own extent.
        k = max(range(3), key=lambda i: abs(a[i]))
        wall = next((f for f in x.get("faces") or [] if f["surface"].get("type") == "Cylinder"), {})
        bb = wall.get("bbox_mm")
        if abs(abs(a[k]) - 1.0) > 1e-9 or not bb:
            raise Skip("joined cylinder is turned against the world axes")
        t = sorted([(bb[0][k] - o[k]) * a[k], (bb[1][k] - o[k]) * a[k]])
    height = t[1] - t[0]
    if height < 1e-9:
        raise Skip("cylinder has no height")
    base = [round(o[k] + t[0] * a[k], 9) for k in range(3)]
    op = _new_or_join(step, ctx)
    out.append(
        {
            "command": "solid.cylinder",
            "params": {
                "radius": f"{round(r, 9)} mm",
                "height": f"{round(height, 9)} mm",
                "base": base,
                "axis": [round(v, 9) for v in a],
                "operation": op,
            },
        }
    )
    return {"radius_mm": r, "height_mm": round(height, 9), "operation": op}


def emit_sphere(step, out, ctx):
    x = _x(step)
    sph = [f["surface"] for f in x.get("faces") or [] if f["surface"].get("type") == "Sphere"]
    if len(sph) != 1 or not sph[0].get("origin") or not sph[0].get("radius_mm"):
        raise Skip("sphere face is not recorded")
    op = _new_or_join(step, ctx)
    out.append(
        {
            "command": "solid.sphere",
            "params": {
                "radius": "{} mm".format(round(sph[0]["radius_mm"], 9)),
                "center": [round(v, 9) for v in sph[0]["origin"]],
                "operation": op,
            },
        }
    )
    return {"radius_mm": sph[0]["radius_mm"], "operation": op}

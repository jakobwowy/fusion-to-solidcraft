# SPDX-License-Identifier: Apache-2.0
"""Threads (19 Dec): Fusion's thread feature as SolidCraft's solid.thread."""

import math
import re

from f2s.errors import Skip
from f2s.model.values import prop
from f2s.translate.context import sc_body

# Fusion's thread type -> SolidCraft's series key
_SERIES = {
    "ISO Metric profile": "iso_metric_coarse",
    "ANSI Metric M Profile": "iso_metric_coarse",
    "ANSI Unified Screw Threads": "unc",
    "BSP Pipe Threads": "bspp_g",
    "NPT": "npt",
}


def _designation(info):
    """Fusion's designation as SolidCraft's thread service reads it, or None."""
    d = (info.get("threadDesignation") or "").strip()
    kind = info.get("threadType") or ""
    if not d:
        return None
    if kind == "BSP Pipe Threads":
        # Fusion writes "G 1/4-19" (threads per inch after the size), SolidCraft takes "G 1/4"
        return re.sub(r"-\d+(\.\d+)?$", "", d)
    if re.match(r"^M\d+(\.\d+)?(x\d+(\.\d+)?)?$", d):
        return d
    return d


def _body_name(name, step):
    """A face record names its body without the component; where the loader gave bodies of one
    name a name of their own ("Körper1 [HArdwarelabs 480 gts v4]", Black Ice), take the one of
    the feature's bodies it stands for."""
    bodies = [b.get("name") for b in (step.get("x") or {}).get("bodies") or []]
    if name in bodies:
        return name
    alike = [b for b in bodies if isinstance(b, str) and b.startswith(name + " [")]
    return alike[0] if len(alike) == 1 else name


def _hole_radius(o, ax, step, ctx):
    """The radius of the hole a Fusion hole feature drilled on this axis before the step, or None."""
    for st in ctx.get("timeline") or []:
        if st.get("index") is not None and step.get("index") is not None and st["index"] >= step["index"]:
            break
        if st.get("entity") != "HoleFeature":
            continue
        p = prop(st, "holeDiameter")
        if isinstance(p, dict):
            p = p.get("expression")
        m = re.match(r"^\s*([0-9.]+)\s*mm\s*$", str(p or ""))
        d = prop(st, "direction")
        d = (d.get("v") if isinstance(d, dict) else d) or []
        pos = prop(st, "holePositionDefinition", "sketchPoints", "items") or []
        if not m or len(d) != 3 or abs(abs(sum(d[k] * ax[k] for k in range(3))) - 1.0) > 1e-6:
            continue
        for it in pos:
            w = (it or {}).get("world")
            if not w:
                continue
            rel = [w[k] - o[k] for k in range(3)]
            along = sum(rel[k] * ax[k] for k in range(3))
            if max(abs(rel[k] - along * ax[k]) for k in range(3)) < 1e-3:
                return float(m.group(1)) / 2.0
    return None


def _on_face_before(face, info, step, ctx):
    """The recorded point, moved onto the face as it was before a modelled internal thread.

    A modelled thread is read after it was cut: the points of an internal one lie at its major
    diameter, out in the groove, where the rebuild's hole has no face. They are pulled in to the
    hole a hole feature drilled on that axis (Black Ice: G 1/4 on 5 mm holes, which Fusion widens,
    M4 on 4 mm holes), else to the nominal size where it is a number (metric)."""
    q = face["point"]
    srf = face.get("surface") or {}
    o, ax, r = srf.get("origin"), srf.get("axis"), srf.get("radius_mm")
    if not (info.get("isInternal") and o and ax and r):
        return q
    r_to = _hole_radius(o, ax, step, ctx)
    if r_to is None:
        try:
            r_to = float(info.get("threadSize")) / 2.0
        except (TypeError, ValueError):
            return q
    rel = [q[k] - o[k] for k in range(3)]
    along = sum(rel[k] * ax[k] for k in range(3))
    radial = [rel[k] - along * ax[k] for k in range(3)]
    return [round(o[k] + along * ax[k] + radial[k] * r_to / r, 9) for k in range(3)]


def emit_thread(step, out, ctx):
    """A thread on cylindrical faces: the designation Fusion names, cosmetic or modelled, its
    length, offset and hand. Fusion's tolerance classes for ANSI metric ("4g6g") are not the
    thread service's, so the class is left to SolidCraft's default."""
    info = prop(step, "threadInfo") or {}
    des = _designation(info)
    if not des:
        raise Skip("thread without a recorded designation")
    faces = [
        f
        for f in (step.get("x") or {}).get("faces") or []
        if (f.get("surface") or {}).get("type") == "Cylinder" and f.get("point") and f.get("body")
    ]
    if not faces:
        raise Skip("thread faces were not recorded as cylinders (a modelled thread read after it was cut)")
    for f in faces:
        f["body"] = _body_name(f["body"], step)
    pts = [_on_face_before(f, info, step, ctx) for f in faces]
    params = {"faces": [{"body": sc_body(f["body"], ctx), "point": p} for f, p in zip(faces, pts)]}
    if len(faces) == 1:
        params = {"face": pts[0]}
    params["designation"] = des
    series = _SERIES.get(info.get("threadType") or "")
    if series:
        params["series"] = series
    if prop(step, "isModeled") is True:
        params["modeled"] = True
    if prop(step, "isRightHanded") is False:
        params["hand"] = "left"
    if prop(step, "isFullLength") is False:
        ln = (step.get("thread") or {}).get("length") or {}
        if ln.get("value_mm"):
            params["length"] = f"{ln['value_mm']} mm"
        off = (step.get("thread") or {}).get("offset") or {}
        if off.get("value_mm"):
            params["offset"] = f"{off['value_mm']} mm"
    resized = _cosmetic_resize(step, info, faces, ctx)
    if resized:
        out.append({"command": "solid.offset_face", "params": resized})
    out.append({"command": "solid.thread", "params": params})
    return {"thread": des, **({"face_resized_mm": resized["distance"]} if resized else {})}


def _cosmetic_resize(step, info, faces, ctx):
    """Fusion sets a shaft under a cosmetic thread to the class's major diameter (M3x0.5 4g6g:
    3.0 -> 2.927 mm over the whole face); SolidCraft's cosmetic thread leaves the model as it is.
    The face is moved by the difference when the volume Fusion lost confirms the diameter before
    was the nominal size (19 Dec, Linsenschraube M3 x 8: 80.650 -> 77.931 mm3). External metric
    threads only."""
    if prop(step, "isModeled") is True or info.get("isInternal") or len(faces) != 1:
        return None
    if info.get("threadType") not in ("ISO Metric profile", "ANSI Metric M Profile"):
        return None
    srf = faces[0].get("surface") or {}
    r1 = srf.get("radius_mm")
    try:
        r0 = float(info.get("threadSize")) / 2.0
    except (TypeError, ValueError):
        return None
    if not r1 or abs(r0 - r1) < 1e-4 or r1 > r0:
        return None
    lo, hi = faces[0].get("bbox_mm") or (None, None)
    ax = srf.get("axis")
    name = faces[0].get("body")
    before = [b for b in ctx.get("fusion_bodies") or [] if b.get("name") == name]
    after = [b for b in step.get("bodies_after") or [] if b.get("name") == name]
    if not (lo and ax and len(before) == 1 and len(after) == 1):
        return None
    length = abs(sum((hi[k] - lo[k]) * ax[k] for k in range(3)))
    lost = before[0].get("volume_mm3", 0) - after[0].get("volume_mm3", 0)
    if length <= 0 or lost <= 0:
        return None
    r0_seen = math.sqrt(r1 * r1 + lost / (math.pi * length))
    if abs(r0_seen - r0) > 0.02:
        return None
    # the recorded point lies on the face after Fusion moved it; push it out to the face before
    o, q = srf.get("origin"), faces[0]["point"]
    if not o:
        return None
    rel = [q[k] - o[k] for k in range(3)]
    along = sum(rel[k] * ax[k] for k in range(3))
    radial = [rel[k] - along * ax[k] for k in range(3)]
    pt = [round(o[k] + along * ax[k] + radial[k] * r0 / r1, 9) for k in range(3)]
    return {"faces": [pt], "distance": f"{round(r1 - r0, 6)} mm", "body": sc_body(name, ctx)}

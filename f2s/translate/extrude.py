# SPDX-License-Identifier: Apache-2.0
"""Extrude."""

from f2s.errors import Skip
from f2s.geometry.frames import frame_normal
from f2s.geometry.planes import offset_along, parallel
from f2s.geometry.vec import dot
from f2s.model.values import _is_zero, _x, expr, op_of, prop
from f2s.translate.sketch import profiles_param


def emit_extrude(step, out, ctx):
    """One extrude per kind of profile: Fusion takes regions and texts in one feature, here
    each text is drawn as its own outline sketch and extruded with the same settings."""
    profs = step.get("profiles") or []
    texts = [p for p in profs if p.get("kind") == "text"]
    rest = [p for p in profs if p.get("kind") != "text"]
    if not texts or (len(texts) == 1 and not rest):
        return _emit_extrude_one(step, out, ctx)
    detail = {}
    if rest:
        detail = _emit_extrude_one(dict(step, profiles=rest), out, ctx) or {}
    for t in texts:
        one = dict(step, profiles=[t])
        if rest and str(step.get("operation")) in ("3", "4"):
            one["operation"] = "3"
        _emit_extrude_one(one, out, ctx)
    return dict(detail, texts=len(texts))


def _x_profile_faces(step):
    """The profile faces as the feature's own `profile` list records them, when that list is
    complete and holds faces only: [{"point", "body"}], else None."""
    prof = (((step.get("x") or {}).get("props") or {}).get("profile")) or {}
    items = prof.get("items") if isinstance(prof, dict) else None
    if not items or prof.get("count") != len(items):
        return None
    out = []
    for it in items:
        face = it.get("face") if isinstance(it, dict) and it.get("_") == "face" else None
        if not isinstance(face, dict) or not isinstance(face.get("point"), list):
            return None
        out.append({"point": face["point"], "body": face.get("body")})
    return out


def _past(off):
    """Fusion's To Object offset as SolidCraft's to_offset.

    19 Dec (AbsaugungMotorUndFilterEinheit Extrusion1, sketch at z 4, face at z 5.92, offset
    -0.5 mm, Fusion's body ends at z 6.42): Fusion's negative offset runs past the object,
    SolidCraft's to_offset runs past it when positive. The sign turns over."""
    s = str(off).strip()
    if s.startswith("-") and "+" not in s[1:] and "-" not in s[1:]:
        return s[1:].strip()
    return f"-({s})"


def _emit_extrude_one(step, out, ctx):
    per_body = None  # [(body, face points)] when the face profile spans several bodies
    d = expr(step.get("distance"))
    to = step.get("to_point")
    through = step.get("extent_definition") == "ThroughAllExtentDefinition" and not d and not to
    if not d and not to and not through:
        raise Skip(
            "no distance expression and no target ({})".format(
                step.get("extent_definition") or "unknown extent"
            )
        )

    if through:
        params = {"through_all": True}
        side = _through_side(step, ctx)
        if side:
            params["direction"] = side
    elif d:
        params = {"distance": d}
    else:
        # "To object": the extrude runs until it meets something. Saying where that something is
        # keeps the intent -- it still lands on the face rather than near where the face was.
        params = {"to": _target_point(step, ctx, to)}
        off = expr(step.get("to_offset"))
        if off and not str(off).startswith("0"):
            params["to_offset"] = _past(off)
    ctx.pop("use_sketch", None)
    faces = step.get("profile_faces") or []
    if not step.get("profiles") and faces:
        # Crosslink 2026-11-15 (evening): the profile is a face of a body (Press Pull).
        if step.get("profile_count") and len(faces) != step["profile_count"]:
            # 18 Dec (CNC-Steuerung Extrusion3, SCU Extrusion9): the feature's own profile list
            # (x.profile) can hold every face when the extractor's face list missed one, or
            # when profile_count counted the faces as one profile.
            full = _x_profile_faces(step)
            if full and (len(full) == step["profile_count"] or len(full) == len(faces)):
                faces = full
            else:
                raise Skip(
                    "only {} of {} profile faces were recorded".format(len(faces), step["profile_count"])
                )
        params.update({"faces": [f["point"] for f in faces], "operation": op_of(step)})
        owners = {f.get("body") for f in faces if f.get("body")}
        if len(owners) == 1:
            got = (ctx.get("names") or {}).get(owners.pop())
            if got:
                params["face_body"] = got
        elif len(owners) > 1 and all(f.get("body") for f in faces):
            # 21 Dec (RegalFürPlattenUndKompressor Extrusion3): end faces of three shelves that
            # lie on the side wall; without a body each pick is ambiguous. One extrude per body.
            names = ctx.get("names") or {}
            groups = {}
            for f in faces:
                groups.setdefault(f["body"], []).append(f["point"])
            if all(names.get(b) for b in groups):
                per_body = [(names.get(b), pts) for b, pts in groups.items()]
    elif not step.get("profiles"):
        # Without a recorded profile the extrude would take whatever sketch came last: in run 6
        # none of the 171 such extrudes came out right. It is a face of the body that Fusion
        # could not report after the extrude had used it (schema 22 reads it rolled back).
        raise Skip("extrude starts from a face of the body, which was not recorded")
    else:
        params.update({"profiles": profiles_param(step, ctx), "operation": op_of(step)})
    if ctx.get("use_sketch"):
        params["sketch"] = ctx.pop("use_sketch")
    if "profiles" in params and params.get("operation") in ("join", "cut", "intersect"):
        tg = _targets(step, ctx, twins="one")
        if tg:
            if params.get("operation") == "join":
                tg += [b for b in _consumed(step, ctx) if b not in tg]
            params["targets"] = tg
    if "profiles" in params and params.get("profiles") is None:
        del params["profiles"]
    # a sketch text is extruded from its own sketch without a profile list (16 Dec)
    so = _start_offset(step, ctx, "profiles" in params or "sketch" in params)
    if so:
        params["start_offset"] = so
    t = expr(step.get("taper"))
    if t and not str(t).startswith("0"):
        params["taper"] = t
    if str(step.get("extent_type")) == "2" or step.get("is_symmetric") in (True, "True"):
        if through:
            # through all both ways: SolidCraft's Two Sides with the second side through all too
            params.pop("direction", None)
            params["through_all2"] = True
        else:
            params["direction"] = "symmetric"
            # 19 Dec (65mmSpindelWassergekühlt Extrusion1, -9 mm): with isFullLength off Fusion's
            # distance is each side's, SolidCraft's default the total; the sign only names the side
            e1 = prop(step, "extentOne") or {}
            if e1.get("isFullLength") is False and "distance" in params:
                params["convention"] = "legacy_per_side"
                dist = str(params["distance"]).strip()
                if dist.startswith("-") and "+" not in dist[1:] and "-" not in dist[1:]:
                    params["distance"] = dist[1:].strip()
    _second_side_to_object(step, params)
    d2 = expr(step.get("distance_two"))
    if d2 and "to2" not in params:
        params["distance2"] = d2
    if per_body:
        for body, pts in per_body:
            out.append({"command": "solid.extrude", "params": dict(params, faces=pts, face_body=body)})
        return {"extrude_per_body": len(per_body)}
    out.append({"command": "solid.extrude", "params": params})
    return {}


def _second_side_to_object(step, params):
    """Two Sides with the second side "To object" (`to2`), changed in place.

    17 Dec (MagnetConnection Extrusion7: both sides to a face, Extrusion6: 0 mm on one side and
    the other to a face): the second side was left out, so the first was built alone, or a
    zero distance was refused. The target is a point of the face Fusion's extentTwo names. A
    first side of 0 mm leaves the second as the only one.
    """
    two = str(step.get("extent_type")) == "1" or step.get("two_sided") in (True, "True")
    if not two or step.get("extent_two_definition") != "ToEntityExtentDefinition":
        return
    ent = prop(step, "extentTwo", "entity") or {}
    face = ent.get("face") or {}
    pt = face.get("point") or ent.get("point")
    if not pt:
        raise Skip("second side runs to an object that was not recorded")
    off = expr(step.get("to_offset_two"))
    off = None if _is_zero(off) else off
    if "distance" in params and _is_zero(params["distance"]):
        del params["distance"]
        params["to"] = [round(v, 9) for v in pt]
        if off:
            params["to_offset"] = _past(off)
        return
    params["to2"] = [round(v, 9) for v in pt]
    if off:
        params["to_offset2"] = _past(off)


def _start_offset(step, ctx, from_sketch):
    """Where the extrude starts, as SolidCraft's start_offset along the sketch normal, or None.

    Fusion can start an extrude away from the profile's plane: at an offset, or at a face
    ("From object"). Leaving that out builds the solid in the wrong place, and a join that
    then lands inside the body adds nothing at all. SolidCraft's start_offset is measured
    along the sketch normal (x_dir x y_dir of the plane it was given), so a face parallel to
    the sketch becomes its signed distance from the plane plus Fusion's own offset.
    """
    kind = step.get("start_definition")
    if not kind or kind == "ProfilePlaneStartDefinition":
        return None
    off = expr(step.get("start_offset"))
    if kind == "OffsetStartDefinition":
        return None if _is_zero(off) else _plane_offset(step, ctx, off, from_sketch)
    if not _is_zero(off):
        raise Skip(f"extrude start {kind} with offset {off} not translated")
    if kind != "FromEntityStartDefinition":
        raise Skip(f"extrude start {kind} not translated")
    if not from_sketch:
        raise Skip("extrude from a body face that starts at an object")
    sketches = {p.get("sketch") for p in step.get("profiles") or [] if p.get("sketch")}
    frame = (ctx.get("frames") or {}).get(next(iter(sketches))) if len(sketches) == 1 else None
    _x(step)  # no feature data at all: say so rather than "not a recorded plane"
    ent = prop(step, "startExtent", "entity") or {}
    surf = (ent.get("face") or {}).get("surface") or {}
    if not surf and ent.get("_") == "construction_plane" and ent.get("origin") and ent.get("normal"):
        # 21 Dec (KehrAbsaugung Extrusion4, ToolsStorage Extrusion2): the start is a construction
        # plane; the extractor records its origin and normal like a planar face's
        surf = {"type": "Plane", "origin": ent["origin"], "normal": ent["normal"]}
    if frame and not surf and not ent:
        got = _start_from_caps(step, frame)
        if got is not None:
            return got
    if not frame or surf.get("type") != "Plane" or not surf.get("origin") or not surf.get("normal"):
        raise Skip("extrude starts at an object that is not a recorded plane")
    n = frame_normal(frame)
    if not parallel(n, surf["normal"]):
        raise Skip("extrude starts at a face that is not parallel to its sketch")
    d = offset_along(surf["origin"], frame["origin"], n)
    d = round(d, 6)
    return None if abs(d) < 1e-9 else f"{d} mm"


def _start_from_caps(step, frame):
    """Where a "From object" extrude starts when the object was not recorded, or None.

    16 Dec (CNC-SpindleControlUnit Extrusion3, BenchDogProject Extrude3, zProbeCNC Extrusion3):
    the extractor could not read the start entity. The extrude's own faces hold its two caps,
    parallel to the sketch and the extrude's distance apart (z = 7.5 and 11.5 for 4 mm); the
    one it runs from is the start. Only when exactly one pair of faces fits.
    """
    dist = (step.get("distance") or {}).get("value_mm")
    if not isinstance(dist, (int, float)) or abs(dist) < 1e-9 or step.get("distance_two"):
        return None
    n = frame_normal(frame)
    offs = sorted(
        {
            round(offset_along(f["surface"]["origin"], frame["origin"], n), 6)
            for f in (step.get("x") or {}).get("faces") or []
            if (f.get("surface") or {}).get("type") == "Plane"
            and f["surface"].get("origin")
            and f["surface"].get("normal")
            and parallel(n, f["surface"]["normal"])
        }
    )
    starts = {a for a in offs for b in offs if abs((b - a) - dist) < 1e-5}
    if not starts and len(offs) == 1 and str(step.get("operation")) in ("0", "1"):
        # 21 Dec (SchraubstockMod Extrusion3): a join from the top face of the body merges its
        # start cap into the body, so only the end cap is left (z = 19 for 14 mm: start z = 5);
        # a cut likewise keeps only its floor
        starts = {round(offs[0] - dist, 6)}
    if len(starts) != 1:
        return None
    d = starts.pop()
    return None if abs(d) < 1e-9 else f"{d} mm"


def _plane_offset(step, ctx, off, from_sketch):
    """Fusion's "Offset" start: the extrude begins `off` away from the profile plane.

    Fusion counts it along its own sketch normal (checked on a new body: sketch at x = 29.2,
    offset 1 mm, the body starts at x = 30.2). SolidCraft counts start_offset along the normal
    of the plane it was given, which is the same frame for most sketches but flipped for a few
    named planes, so the sign follows the two normals. The expression stays as it is, so the
    offset still follows a parameter.
    """
    if not from_sketch:
        raise Skip("extrude from a body face with an offset start")
    sketches = {p.get("sketch") for p in step.get("profiles") or [] if p.get("sketch")}
    if len(sketches) != 1:
        raise Skip("offset start with profiles from several sketches")
    name = next(iter(sketches))
    built = (ctx.get("frames") or {}).get(name)
    fusion = (ctx.get("fusion_frames") or {}).get(name)
    if not built or not fusion:
        raise Skip("offset start on a sketch without a recorded frame")
    s = dot(frame_normal(built), frame_normal(fusion))
    if abs(abs(s) - 1) > 1e-6:
        raise Skip("offset start on a sketch whose plane differs from Fusion's")
    return off if s > 0 else f"-({off})"


def _target_point(step, ctx, to):
    """Where a "To object" extrude ends: a point on the target face.

    The flat `to_point` is read with the timeline rolled back and can be a point the start
    plane touches, such as the pole of a sphere the sketch sits on. SolidCraft then refuses
    the target as the place the extrude starts. Fusion's own record of the face has another
    point on it; take that one when the flat point lies in the sketch plane.
    """
    # 15 Dec (X-Belt-Tensioner Extrusion5): the flat point can also lie off the target face
    # altogether (x = -6.4 for a face on the plane x = 7), and the extrude then ends nowhere.
    # Fusion's record of the face names its plane: a point not on it is not the target.
    for path in (("extentOne", "entity"), ("extentDefinition", "toEntity")):
        face = (prop(step, *path) or {}).get("face") or {}
        surf, q = face.get("surface") or {}, face.get("point")
        if surf.get("type") == "Plane" and q and surf.get("origin") and surf.get("normal"):
            if abs(offset_along(to, surf["origin"], surf["normal"])) > 1e-3:
                return q
            break
    sketches = {p.get("sketch") for p in step.get("profiles") or [] if p.get("sketch")}
    frame = (ctx.get("frames") or {}).get(next(iter(sketches))) if len(sketches) == 1 else None
    if not frame or abs(offset_along(to, frame["origin"], frame_normal(frame))) > 1e-6:
        return to
    for path in (("extentOne", "entity"), ("extentDefinition", "toEntity")):
        q = (prop(step, *path) or {}).get("face", {}).get("point")
        if q and abs(offset_along(q, frame["origin"], frame_normal(frame))) > 1e-6:
            return q
    return to


def _targets(step, ctx, twins=None):
    """The rebuild's names of the bodies Fusion's join, cut or intersect worked on, or None.

    Without targets SolidCraft takes every body the tool touches; Fusion takes the bodies
    chosen in the feature. A lid joined beside the body it rests on was merged into both.
    Only when every recorded body has exactly one counterpart, else the engine decides.

    twins: a body of a component placed more than once has twins of its name and component,
    and Fusion's feature in that component works on all of them. Without targets the engine
    took whatever lay in the place (MFT-Table-SchulladenFrontenGriffFrässung, 16 Dec: a hole
    into another drawer front in the same spot, a join that merged both twins and an insert).
    "all" (holes): every rebuilt twin is a target, a hole drills only where it meets one.
    "one" (joins, cuts): the first twin only; f2s.twins copies the result onto the others.
    """
    x = step.get("x") or {}
    bs = x.get("bodies") or []
    if not bs or x.get("body_count") != len(bs):
        return None
    fusion = ctx.get("fusion_bodies") or []
    names, groups, out = ctx.get("names") or {}, ctx.get("groups") or {}, []
    for b in bs:
        n = b.get("name")
        same = [i for i, f in enumerate(fusion) if f.get("name") == n]
        if twins and len(same) > 1 and n not in groups:
            comps = {fusion[i].get("component") for i in same}
            if comps != {b.get("component")}:
                return None
            from f2s.translate.context import rebuilt_of

            try:
                for i in same if twins == "all" else same[:1]:
                    out.extend(sb for sb in rebuilt_of(i, fusion, ctx) if sb not in out)
            except Skip:
                return None
            continue
        if len(same) != 1 or n in groups or not names.get(n):
            return None
        out.append(names[n])
    return out if len(set(out)) == len(out) else None


def _consumed(step, ctx):
    """The rebuild's names of bodies a join took in: there before the step, gone after it.

    17 Dec (MagnetConnection Extrusion7): Fusion's join merged a small body the tool touched
    into the one it names; the feature lists only the body it changed, and with that as the
    only target the small body stayed apart in the rebuild. Only bodies with a name of their
    own on both sides and a counterpart.
    """
    after = step.get("bodies_after")
    if not isinstance(after, list):
        return []
    before = ctx.get("fusion_bodies") or []
    names, groups = ctx.get("names") or {}, ctx.get("groups") or {}
    left = {b.get("name") for b in after}
    count = {}
    for b in before:
        count[b.get("name")] = count.get(b.get("name"), 0) + 1
    return [
        names[n] for n, k in count.items() if k == 1 and n not in left and n not in groups and names.get(n)
    ]


def _through_side(step, ctx):
    """ "negative" when the through-all extrude runs against the sketch normal, else None.

    The bodies Fusion's feature worked on show the side: when all of them lie on one side of
    the sketch plane, that is it. Fusion's own `isPositiveDirection` did not say the same in
    the one design seen (a cut into a wall along the normal recorded false), so it is used
    only where the bodies leave the side open, turned over where SolidCraft's plane faces
    the other way.
    """
    sketches = {p.get("sketch") for p in step.get("profiles") or [] if p.get("sketch")}
    name = next(iter(sketches)) if len(sketches) == 1 else None
    built = (ctx.get("frames") or {}).get(name)
    boxes = [b.get("bbox_mm") for b in (step.get("x") or {}).get("bodies") or []]
    if built and boxes and all(boxes):
        n = frame_normal(built)
        ds = [
            offset_along([box[i][0], box[j][1], box[k][2]], built["origin"], n)
            for box in boxes
            for i in (0, 1)
            for j in (0, 1)
            for k in (0, 1)
        ]
        if min(ds) >= -1e-6 and max(ds) > 1e-6:
            return None
        if max(ds) <= 1e-6 and min(ds) < -1e-6:
            return "negative"
        # 21 Dec (Messerhalter Extrude2): a slot cut from a slanted side face; the box of the
        # slanted body reaches both sides of the plane. Its centre of mass does not: it lies on the
        # side the feature worked on. isPositiveDirection said the opposite here.
        coms = [b.get("center_of_mass") for b in (step.get("x") or {}).get("bodies") or []]
        if coms and all(coms):
            cs = [offset_along(c, built["origin"], n) for c in coms]
            if min(cs) > 1e-3:
                return None
            if max(cs) < -1e-3:
                return "negative"
    pos = prop(step, "extentOne", "isPositiveDirection")
    if pos is None:
        return None
    fusion = (ctx.get("fusion_frames") or {}).get(name)
    if built and fusion and dot(frame_normal(built), frame_normal(fusion)) < 0:
        pos = not pos
    return None if pos else "negative"

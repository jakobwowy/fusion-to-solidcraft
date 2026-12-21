# SPDX-License-Identifier: Apache-2.0
"""Components, carried and untyped steps, steps taken from Fusion's states."""

import os

from f2s import config
from f2s.errors import Skip

_IDENTITY = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def _box_key(b):
    bb = b.get("bbox_mm") or [[0, 0, 0], [0, 0, 0]]
    return (
        b.get("name"),
        b.get("component"),
        tuple(round(v, 3) for q in bb for v in q),
        round(b.get("volume_mm3") or 0.0, 1),
    )


def _moved_box(bb, m):
    """The extent of box bb after the rigid motion m (3x4 rows, mm)."""
    pts = [[bb[a][0], bb[b][1], bb[c][2]] for a in (0, 1) for b in (0, 1) for c in (0, 1)]
    q = [[sum(m[r][k] * p[k] for k in range(3)) + m[r][3] for r in range(3)] for p in pts]
    return [[min(v[k] for v in q) for k in range(3)], [max(v[k] for v in q) for k in range(3)]]


def _instance_motions(step, comp, ctx):
    """Rigid motions (rows, mm) from each known placement of `comp` to the one this step adds."""
    from f2s.translate.joint import motion

    places = ctx.get("placements") or {}
    new = [
        a
        for a in step.get("occurrences_added") or []
        if a.get("component") == comp and isinstance(a.get("after"), list) and len(a["after"]) == 16
    ]
    if len(new) != 1:
        return []
    out = []
    for path, (c, m) in places.items():
        if c == comp and path != new[0].get("full_path"):
            out.append(motion(m, new[0]["after"]))
    return out


def _instance_copies(step, after, before, comp, ctx):
    """Another placement of a component this design already built (TopPlate's
    LangLochEinsatzNegative:2..5, ParallelAnschlag's FixierRing (1), VacuumPod's
    BenchDogNegativ:2).

    Each body the new placement brings is the twin of one already there: same name, component
    and volume. Fusion pastes a placement where the first one is (a joint after it moves it), or
    puts it at its own spot right away; then the twin is where the motion between the two
    recorded placements takes it. The twins may belong to components inside the placement
    (MFT-Table's GriffEinsatz): a placement copies what it holds.
    -> [(rebuilt names, 16-value matrix)] one per new body, or None when a body has no twin.
    """
    import collections

    have = collections.Counter(_box_key(b) for b in before)
    new = collections.Counter(_box_key(b) for b in after)
    extra = new - have
    if sum(extra.values()) != len(after) - len(before) or not extra:
        return None
    from f2s.translate.context import rebuilt_of

    motions = None
    out = []
    for key, n in extra.items():
        src = [i for i, b in enumerate(before) if _box_key(b) == key]
        mat = _IDENTITY
        if not src:
            # not in place: a twin elsewhere that one of the placement motions brings here
            if motions is None:
                motions = _instance_motions(step, comp, ctx)
            target = [list(key[2][0:3]), list(key[2][3:6])]
            for m in motions:
                hit = [
                    i
                    for i, b in enumerate(before)
                    if (b.get("name"), b.get("component"), round(b.get("volume_mm3") or 0.0, 1))
                    == (key[0], key[1], key[3])
                    and b.get("bbox_mm")
                    and all(
                        abs(u - v) < 1e-2
                        for qa, qb in zip(_moved_box(b["bbox_mm"], m), target)
                        for u, v in zip(qa, qb)
                    )
                ]
                if hit:
                    src, mat = hit, [round(v, 12) for row in m for v in row]
                    break
        if not src:
            return None
        try:
            got = rebuilt_of(src[0], before, ctx)
        except Skip:
            return None
        out.extend([(got, mat)] * n)
    return out


def _hidden_now(step, comp, solid, before, out, ctx):
    """A placement switched off in Fusion: its bodies stay, but drop out of Fusion's list.

    18 Dec (Kabeldurchführung, BasisKomponente:1 and BasisKomponenteGeteilt(Spiegeln):1 at the end
    of the timeline): the placement entry comes again with its light bulb off, and Fusion's
    bodies after it lack the component's body. It was read as a placement with -1 bodies. The
    bodies are kept, marked hidden (ctx["hidden_in_fusion"], so the step checks still pair them),
    and hidden in the rebuild as well. Returns the step detail, or None when it is not this."""
    if step.get("visible") is not False or comp not in (ctx.get("components") or set()):
        return None
    key = lambda b: (b.get("name"), b.get("component"))  # noqa: E731
    now = {key(b) for b in solid}
    hid = ctx.setdefault("hidden_in_fusion", [])
    listed = [b for b in before if not any(key(b) == key(h) for h in hid)]
    gone = [b for b in listed if key(b) not in now]
    if not gone or any(b.get("component") != comp for b in gone) or len(listed) - len(gone) != len(solid):
        return None
    from f2s.translate.context import rebuilt_of

    names = []
    for b in gone:
        i = before.index(b)
        names += rebuilt_of(i, before, ctx)
    for b in gone:
        hid.append(dict(b, visible=False))
    out.append({"command": "browser.visibility", "params": {"visible": False, "items": names}})
    return {"component": comp, "hidden": names}


def _removed_now(step, comp, solid, before, out, ctx):
    """A placement deleted in Fusion: its entry comes again and all its bodies are gone.

    21 Dec (StromanschlussFürAbsaugung, ConnectionZ-AxisRouter:1 at step 10): the placement
    built its body in steps 1-9, then shows up a second time with the light bulb on, and
    Fusion's bodies after it lack every body of the component (the component is not in the
    final design either). It was read as a placement with -1 bodies and the body stayed. The
    rebuilt bodies are removed. Returns the step detail, or None when it is not this."""
    if step.get("visible") is False or comp not in (ctx.get("components") or set()):
        return None
    key = lambda b: (b.get("name"), b.get("component"))  # noqa: E731
    now = {key(b) for b in solid}
    hid = {key(h) for h in ctx.get("hidden_in_fusion") or []}
    listed = [b for b in before if key(b) not in hid]
    gone = [b for b in listed if key(b) not in now]
    if not gone or any(b.get("component") != comp for b in gone) or len(listed) - len(gone) != len(solid):
        return None
    if any(b.get("component") == comp for b in solid):
        return None  # only part of the component's bodies vanished: not a deleted placement
    # Only bodies paired by shape: MFT-CNC-Old deletes four placements while just a few dozen of
    # its 200-300 bodies pair, and the fallback by name removed a body of another component.
    pairs = getattr(ctx.get("names"), "pairs", None)
    if pairs is None or len(pairs) != len(before):
        return None
    names = []
    for b in gone:
        got = pairs[before.index(b)]
        if not got:
            return None
        names += [n for n in got if n not in names]
    out.append({"command": "solid.remove", "params": {"bodies": names}})
    return {"component": comp, "removed": names}


def emit_occurrence(step, out, ctx):
    """Crosslink 2026-11-15 (evening): a component placed in the design.

    A new, empty component becomes a SolidCraft component of the same name. The features that
    follow are still built in the design's own space (Fusion's timeline does not say which
    component a feature belongs to, and all recorded geometry is in world coordinates); at the
    end of the script the bodies are moved into the components Fusion had them in.
    A component that arrives with bodies (pasted, inserted or linked from another design) has
    no recipe in this timeline and no exported state yet.
    """
    comp = step.get("component")
    if not comp:
        raise Skip("component has no recorded name")
    if step.get("referenced") and step.get("link"):
        got = _emit_linked(step, comp, out, ctx)
        if got is not None:
            return got
    after, before = step.get("bodies_after"), ctx.get("fusion_bodies") or []
    if isinstance(after, list):
        solid = [b for b in after if b.get("solid") is not False]
        # 19 Dec (AbsaugungMotorUndFilterEinheit, DummyFilterPlatte:1 switched off at step 50):
        # bodies of placements switched off earlier stay in ctx["fusion_bodies"] but are not in
        # Fusion's list, so every later empty component read as one arriving with -1 bodies.
        # Count only what Fusion lists.
        hid = {(b.get("name"), b.get("component")) for b in ctx.get("hidden_in_fusion") or []}
        listed = [b for b in before if (b.get("name"), b.get("component")) not in hid]
        if len(solid) > len(listed) and not step.get("referenced"):
            copies = _instance_copies(step, solid, before, comp, ctx)
            if copies:
                for group, mat in copies:  # one copy per new body: a list may not name a body twice
                    out.append(
                        {
                            "command": "solid.move",
                            "params": {"bodies": group, "copy": True, "matrix": mat},
                        }
                    )
                ctx.setdefault("components", set()).add(comp)
                return {"component": comp, "instance_of": comp, "bodies_copied": len(copies)}
        hidden = _hidden_now(step, comp, solid, before, out, ctx)
        if hidden is not None:
            return hidden
        removed = _removed_now(step, comp, solid, before, out, ctx)
        if removed is not None:
            return removed
        if len(solid) != len(listed):
            raise Skip(
                "component arrives with {} bodies and no recipe for them{}".format(
                    len(solid) - len(listed), " (linked design)" if step.get("referenced") else ""
                )
            )
    elif step.get("bodies") or step.get("referenced"):
        raise Skip("component arrives with bodies and no recipe for them")
    made = ctx.setdefault("components", set())
    if comp in made:
        return {"carried": True}
    out.append({"command": "component.create", "params": {"name": comp, "activate": False}})
    made.add(comp)
    return {"component": comp}


def linked_sc(link):
    """The design file an assembly links for this linked design, or None.

    Its translation when that ends with Fusion's bodies, else its exact geometry (the
    .geometry.sc the run writes from Fusion's final state) when that matches; a translation
    known to be wrong would carry its mistake into every assembly that uses it.
    -> (path, "translation" | "geometry") or None
    """
    import json

    root = config.LINKED_ROOT
    if not root or not isinstance(link, dict) or not link.get("path"):
        return None
    base = os.path.join(root, link["path"])
    try:
        with open(base + ".coverage.json", encoding="utf-8") as fh:
            cov = json.load(fh)
    except (OSError, ValueError):
        return None
    if cov.get("final_bodies_match") and os.path.isfile(base + ".sc"):
        return base + ".sc", "translation"
    geo = cov.get("geometry_sc") or {}
    if geo.get("matches") and os.path.isfile(base + ".geometry.sc"):
        return base + ".geometry.sc", "geometry"
    return None


def _links_designs(path):
    """Whether the translation at `path` links other designs itself (its script inserts one)."""
    script = os.path.splitext(path)[0] + ".json"
    try:
        with open(script, encoding="utf-8") as fh:
            return "component.insert_design" in fh.read()
    except OSError:
        return False


def _emit_linked(step, comp, out, ctx):
    """Schema 29: a placement of another design that this run translated as well.

    The assembly links that design's .sc (component.insert_design), as Fusion links the design,
    and puts the placement where Fusion has it. The step check then compares the bodies that
    came in with Fusion's; a linked design whose translation is not right is caught there and
    Fusion's state is taken instead, as before. -> the step's record, or None (not translated)
    """
    found = linked_sc(step.get("link"))
    if found is None:
        return None
    path, kind = found
    full = step.get("full_path") or ""
    m = step.get("transform")
    # Schema 30: the placement as the step brought it in, from the model's own list. The
    # timeline record's matrix is where the placement is at the END of the design (Absaugsystem's
    # IGM-Zyklon: turned and 600 mm away, put there later by joints, which would then move it
    # a second time); KugelVentil's M90S_ali:3 has neither path nor matrix in its record.
    added = [
        a
        for a in step.get("occurrences_added") or []
        if a.get("linked") and a.get("component") == comp and isinstance(a.get("after"), list)
    ]
    if len(added) == 1 and (not full or added[0].get("full_path") in (full, None, "")):
        full, m = added[0].get("full_path") or full, added[0]["after"]
    if not full or "+" in full or not (isinstance(m, list) and len(m) == 16):
        # Fusion gave no place for it (a placement inside another component): not yet
        return None
    placed = ctx.setdefault("linked_placements", {})
    if full and full in placed:
        return {"carried": True}  # the same placement again (Fusion lists some twice)
    links = ctx.setdefault("linked_components", {})
    n = links.get(comp, 0) + 1
    params = {"path": path, "name": comp}
    occ = f"{comp}:{n}"
    if n > 1 and (comp in (ctx.get("linked_emptied") or ()) or _links_designs(path)):
        # an earlier Fusion state took bodies from the shared component: a copy of its own.
        # 18 Dec (MFT table, VacuumPod:2): the same for a design that links designs itself;
        # SolidCraft's reuse brings only its own bodies, not those of the designs it links.
        params["name"] = f"{comp} #{n}"
        occ = f"{comp} #{n}:1"
    elif n > 1:
        params["reuse"] = True
    out.append({"command": "component.insert_design", "params": params})
    # Fusion's matrix is row-major with its translation in cm
    rows = [m[0:3] + [m[3] * 10.0], m[4:7] + [m[7] * 10.0], m[8:11] + [m[11] * 10.0]]
    ident = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
    if any(abs(a - b) > 1e-9 for r, q in zip(rows, ident) for a, b in zip(r, q)):
        out.append(
            {
                "command": "occurrence.move",
                "params": {"occurrence": occ, "to_matrix": rows, "move_grounded": True},
            }
        )
    links[comp] = n
    placed[full] = occ
    ctx.setdefault("components", set()).add(comp)
    return {"component": comp, "linked": step["link"].get("path"), "linked_file": kind, "occurrence": occ}


def _import_name(step, k=0):
    """A name of its own for the component an import makes. Left alone it is named after the
    file's product, which is the design or one of its components: several imports then share a
    name with each other and with the components the script creates (Skadis Tray: "ambiguous
    component", 7 matches)."""
    return "{} (Fusion state, step {}{})".format(
        step.get("name") or "import", step.get("index"), "" if not k else f", part {k + 1}"
    )


def state_files(st, src_dir):
    """The STEP files that hold a recorded state: the export itself, unless Fusion left every
    body out of it (one design: 14 of 14, the file is an empty shell), and the file with the
    bodies written from their copies."""
    paths = []
    main = os.path.join(src_dir or "", st.get("file") or "")
    all_missing = st.get("missing") and len(st["missing"]) >= len(st.get("bodies") or [])
    if st.get("file") and os.path.exists(main) and not all_missing:
        paths.append(main)
    extra = os.path.join(src_dir or "", st.get("extra_file") or "")
    if st.get("extra_file") and os.path.exists(extra):
        paths.append(extra)
    return paths


def emit_state_step(step, out, ctx):
    """Crosslink 2026-11-15: bodies that came into Fusion from outside (base feature, derive).

    There is no recipe for them, so the extractor (schema 19) wrote the model as it stood right
    after the step as a STEP file. As the first modelling step that file is the imported bodies
    and nothing else, and it goes in as SolidCraft's Import base feature. Later in a timeline
    the file also holds everything built before it, and inserting it would double those bodies.
    """
    st = step.get("state_step") or {}
    if (
        step.get("entity") == "BaseFeature"
        and st.get("bodies") == []
        and not st.get("bodies_shown")
        and step.get("bodies_after") in (None, [])
        and not ctx.get("fusion_bodies")
    ):
        # An empty base feature at the start (Fusion makes one for direct edits that were
        # never used): its file holds no solid, and SolidCraft refuses to import it.
        return {"carried": True, "empty_base_feature": True}
    if not st.get("file"):
        raise Skip(
            "no exported state for this imported body ({})".format(
                st.get("error") or "extracted before schema 19"
            )
        )
    path = os.path.join(ctx.get("src_dir") or "", st["file"])
    if not os.path.exists(path):
        raise Skip("exported state file {} is missing".format(st["file"]))
    detail = {"state_step": st["file"]}
    if ctx.get("fusion_bodies") and st.get("scope") not in ("feature", "changed"):
        # The file holds the whole model, not only the import (schema 19 files, and derive
        # steps, which do not name their bodies). With the engine at hand the doubles are
        # taken out again right after the insert; without it the step cannot be trusted.
        if not ctx.get("cli"):
            raise Skip("imported body arrives after other bodies; the exported state holds those too")
        detail["drop_doubles"] = True
    # Schema 22: bodies Fusion left out of that file are in a second one, written from copies.
    for k, one in enumerate(state_files(st, ctx.get("src_dir"))):
        out.append({"command": "file.insert_step", "params": {"path": one, "name": _import_name(step, k)}})
    if st.get("extra_file"):
        detail["extra_file"] = st["extra_file"]
    return detail


def stl_extent(path):
    """Largest extent of an STL's bounding box in the file's own units, or None."""
    import struct

    try:
        size = os.path.getsize(path)
        lo, hi = [float("inf")] * 3, [float("-inf")] * 3
        with open(path, "rb") as fh:
            head = fh.read(84)
            n = struct.unpack("<I", head[80:84])[0] if len(head) == 84 else 0
            if len(head) == 84 and size == 84 + n * 50 and n:
                for _ in range(n):
                    rec = fh.read(50)
                    v = struct.unpack("<12f", rec[:48])
                    for q in (v[3:6], v[6:9], v[9:12]):
                        for k in range(3):
                            lo[k] = min(lo[k], q[k])
                            hi[k] = max(hi[k], q[k])
            else:
                fh.seek(0)
                for line in fh.read().decode("ascii", "replace").splitlines():
                    w = line.split()
                    if len(w) == 4 and w[0] == "vertex":
                        for k in range(3):
                            lo[k] = min(lo[k], float(w[k + 1]))
                            hi[k] = max(hi[k], float(w[k + 1]))
        ext = max(hi[k] - lo[k] for k in range(3))
        return ext if ext == ext and ext not in (float("inf"), float("-inf")) else None
    except Exception:
        return None


def emit_untyped(step, out, ctx):
    """A step Fusion's API gives no type ("Feature"). A mesh import (schema 22 writes the mesh
    as a file) goes in as a mesh body; anything else has nothing to translate from."""
    files = [m for m in step.get("mesh_files") or [] if m.get("file")]
    if not files:
        raise Skip("no mapping for Feature yet")
    for m in files:
        path = os.path.join(ctx.get("src_dir") or "", m["file"])
        if not os.path.exists(path):
            raise Skip("mesh file {} is missing".format(m["file"]))
        params = {"path": path}
        want = m.get("extent_mm")
        got = stl_extent(path) if path.lower().endswith(".stl") else None
        if want and got:
            # which unit the file is written in: the one that gives the mesh its size in Fusion
            unit = min(
                (("mm", 1.0), ("cm", 10.0), ("m", 1000.0), ("in", 25.4)), key=lambda u: abs(got * u[1] - want)
            )
            if abs(got * unit[1] - want) > 0.01 * want + 0.01:
                raise Skip("mesh file {} does not have the size the mesh had in Fusion".format(m["file"]))
            params["units"] = unit[0]
        out.append({"command": "file.insert_mesh", "params": params})
    return {"meshes": len(files)}


def emit_carried(step, out, ctx):
    """Construction planes, axes and points: no command of their own. The features that use
    them (sketches, mirrors, splits) carry the geometry itself, so the model is the same; what
    is lost is the named object to edit. Reported as `carried`, not as translated."""
    return {"carried": True}

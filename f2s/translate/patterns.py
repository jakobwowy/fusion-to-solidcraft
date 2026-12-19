# SPDX-License-Identifier: Apache-2.0
"""Rectangular and circular patterns."""

from f2s.errors import Skip
from f2s.model.values import _unwrap, _x, inp, prop
from f2s.translate.context import sc_bodies


def _pattern_subject(step, ctx):
    """What a pattern repeats -> {"features": [...]} or {"bodies": [...]} in the rebuild."""
    ie = inp(step, "inputEntities") or prop(step, "inputEntities")
    if not isinstance(ie, dict) or not ie.get("items"):
        raise Skip("pattern has no recorded inputs")
    if ie.get("count", 0) > len(ie["items"]):
        raise Skip("pattern of {} entities is larger than what was recorded".format(ie["count"]))
    kinds = {it.get("_") if isinstance(it, dict) else None for it in ie["items"]}
    if kinds == {"body"}:
        return {"bodies": [b for it in ie["items"] for b in sc_bodies(it["body"].get("name"), ctx)]}
    if kinds == {"object"}:
        feats = []
        for it in ie["items"]:
            nm = it.get("name")
            if not nm:
                raise Skip("pattern repeats a feature whose name was not recorded (before schema 21)")
            got = (ctx.get("sc_features") or {}).get(nm)
            if not got:
                raise Skip(f"pattern repeats {nm}, which is not in the rebuild")
            feats.extend(got)
        return {"features": feats}
    raise Skip("pattern of {} is not translated yet".format("/".join(sorted(str(k) for k in kinds))))


def _count_of(v):
    e = _unwrap(v)
    if e is None:
        raise Skip("pattern has no recorded quantity")
    return e


def emit_rect_pattern(step, out, ctx):
    x = _x(step)
    pr = x.get("props") or {}
    params = _pattern_subject(step, ctx)
    extent = pr.get("patternDistanceType") == 0  # 0: distance is first to last, 1: spacing
    for n, (dk, qk, sk, sym) in enumerate(
        (
            ("directionOne", "quantityOne", "distanceOne", "isSymmetricInDirectionOne"),
            ("directionTwo", "quantityTwo", "distanceTwo", "isSymmetricInDirectionTwo"),
        ),
        1,
    ):
        q = pr.get(qk) or {}
        if n == 2 and (q.get("value") or 1) <= 1:
            continue
        d = _unwrap(pr.get(dk))
        dist = _unwrap(pr.get(sk))
        if not d or dist is None:
            raise Skip(f"pattern direction {n} was not recorded")
        count = _count_of(q)
        tag = "" if n == 1 else "2"
        params[f"dir{n}"] = [round(c, 9) for c in d]
        params[f"count{n}"] = count
        params[f"spacing{n}"] = f"({dist}) / (({count}) - 1)" if extent else dist
        if pr.get(sym):
            params["alignment" + tag] = "center"
    out.append({"command": "solid.pattern.rectangular", "params": params})
    return {"pattern": sorted(k for k in params if k in ("features", "bodies"))[0]}


def emit_circ_pattern(step, out, ctx):
    x = _x(step)
    pr = x.get("props") or {}
    params = _pattern_subject(step, ctx)
    ax = pr.get("axis") or inp(step, "axis")
    if not isinstance(ax, dict):
        raise Skip("pattern axis was not recorded")
    kind = ax.get("_")
    if kind == "construction_axis" and ax.get("origin") and ax.get("direction"):
        params["axis"] = {"origin": ax["origin"], "dir": ax["direction"]}
    elif kind == "face" and (ax.get("face") or {}).get("point"):
        params["axis"] = {"face": ax["face"]["point"]}
    elif kind == "edge" and (ax.get("edge") or {}).get("point"):
        params["axis"] = {"edge": ax["edge"]["point"]}
    else:
        raise Skip(f"pattern axis {kind} is not translated yet")
    params["count"] = _count_of(pr.get("quantity"))
    ang = _unwrap(pr.get("totalAngle"))
    if ang:
        params["angle"] = ang
    if pr.get("isSymmetric"):
        params["alignment"] = "center"
    out.append({"command": "solid.pattern.circular", "params": params})
    return {"pattern": sorted(k for k in params if k in ("features", "bodies"))[0]}


def as_feature_pattern(cmds, ctx):
    """19 Dec: a body pattern (one command) as a pattern of the features that built its bodies,
    when those features touched nothing else. -> [command] or None"""
    if len(cmds) != 1 or not str(cmds[0].get("command", "")).startswith("solid.pattern."):
        return None
    params = cmds[0].get("params") or {}
    bodies = params.get("bodies")
    if not bodies:
        return None
    per_body = ctx.get("sc_body_features") or {}
    per_feat = ctx.get("sc_feature_bodies") or {}
    feats = []
    for b in bodies:
        for f in per_body.get(b) or []:
            if f not in feats:
                feats.append(f)
    if not feats or any(not (per_feat.get(f) or set()) <= set(bodies) for f in feats):
        return None
    alt = {k: v for k, v in params.items() if k != "bodies"}
    alt["features"] = feats
    return [{"command": cmds[0]["command"], "params": alt}]

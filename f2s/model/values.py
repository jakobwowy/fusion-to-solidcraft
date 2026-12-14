# SPDX-License-Identifier: Apache-2.0
"""Values out of a timeline record: expressions, units, operations, raw feature data."""

import re

from f2s.errors import Skip

# Fusion's FeatureOperations enum arrives as a number; these are its documented values.
OPERATION = {
    "0": "join",
    "1": "cut",
    "2": "intersect",
    "3": "new",
    "4": "new",
    "JoinFeatureOperation": "join",
    "CutFeatureOperation": "cut",
    "IntersectFeatureOperation": "intersect",
    "NewBodyFeatureOperation": "new",
    "NewComponentFeatureOperation": "new",
}

# FeatureExtentTypes.
EXTENT = {"0": "one_side", "1": "two_sides", "2": "symmetric"}

# Fusion stores lengths in centimetres; everything written here is millimetres.
CM_UNITS = {"cm"}
UNITS = {"mm", "cm", "m", "in", "ft", "deg", "rad"}


def order_parameters(params):
    """Define parameters before whatever uses them.

    Fusion lists user parameters in creation order, which is not dependency order -- a design can
    define "length = cutOut * 2" before "cutOut" exists. Emitting that order verbatim fails on the
    first forward reference, so sort dependencies first and leave genuine cycles in their original
    place for the engine to reject with its own message.
    """
    by_name = {p["name"]: p for p in params if p.get("name")}
    ordered, state = [], {}

    def visit(name):
        if state.get(name) == "done":
            return
        if state.get(name) == "visiting":
            return  # a cycle: leave it, the expression engine will report it properly
        state[name] = "visiting"
        p = by_name[name]
        for tok in re.findall(r"\b[A-Za-z_]\w*\b", p.get("expression") or ""):
            if tok in by_name and tok != name:
                visit(tok)
        state[name] = "done"
        ordered.append(p)

    for p in params:
        if p.get("name"):
            visit(p["name"])
    return ordered


def expr(v, default=None):
    """Prefer Fusion's expression over its number: the expression is what stays parametric."""
    if isinstance(v, dict):
        e = v.get("expression")
        if e:
            return e
        mm = v.get("value_mm")
        if mm is not None:
            return f"{round(mm, 9)} mm"
    return default


def op_of(step, default="auto"):
    o = step.get("operation")
    return OPERATION.get(str(o), default) if o is not None else default


def _is_zero(e):
    m = re.match(r"^\s*[-+]?0*(\.0*)?\s*(mm|cm|m|in|ft)?\s*$", str(e or "0"))
    return bool(m)


# ---------------------------------------------------------------------------
# Crosslink 2026-11-15: features that need the schema 18 extras (`x`) and body names
# ---------------------------------------------------------------------------


def _x(step):
    x = step.get("x")
    if not x:
        raise Skip("timeline has no feature data for this step (extracted before schema 18)")
    return x


# Where a step's values live. The extractor writes a curated set of fields flat on the step
# (`distance`, `profiles`, `edge_sets`, ...) and the feature's full reflection under `x`:
# `x.props` (its properties, read after the step) and `x.inputs` (what it works on, read with the
# timeline rolled back to just before it). On a corpus of 32 designs the flat fields and their
# counterparts in `x.props` never disagreed; the reflection holds more (a hole's target face, a
# symmetric flag the flat record leaves out). `tools/field_inventory.py` lists, per feature type,
# what is where.


def _walk(v, path):
    for k in path:
        v = v.get(k) if isinstance(v, dict) else None
    return v


def prop(step, *path):
    """step.x.props[path[0]][path[1]]..., or None where any level is missing."""
    return _walk((step.get("x") or {}).get("props"), path)


def inp(step, *path):
    """step.x.inputs[path[0]][path[1]]..., or None where any level is missing."""
    return _walk((step.get("x") or {}).get("inputs"), path)


def _unwrap(v):
    """A parameter record -> its expression; a point/vector record -> its numbers."""
    if isinstance(v, dict):
        k = v.get("_")
        if k == "parameter":
            return v.get("expression")
        if k in ("point", "vertex", "construction_point"):
            return v.get("mm")
        if k == "vector":
            return v.get("v")
    return v


def _mm(e):
    m = re.match(r"^\s*([-+]?[0-9.]+)\s*(mm)?\s*$", str(e or ""))
    return float(m.group(1)) if m else None

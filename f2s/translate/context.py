# SPDX-License-Identifier: Apache-2.0
"""Body names: Fusion's names to the rebuild's."""

from f2s.errors import Skip


def _body_names(v):
    """Fusion body names out of a described body, list of bodies, or collection record."""
    if v is None:
        return []
    if isinstance(v, dict) and v.get("_") == "body":
        return [v["body"].get("name")]
    if isinstance(v, dict) and v.get("_") == "list":
        if v.get("count", 0) > len(v.get("items") or []):
            raise Skip("selection of {} entities is larger than what was recorded".format(v["count"]))
        out = []
        for it in v.get("items") or []:
            if not (isinstance(it, dict) and it.get("_") == "body"):
                raise Skip(
                    "selection holds {} rather than bodies".format(
                        (it or {}).get("_") or (it or {}).get("type") if isinstance(it, dict) else it
                    )
                )
            out.append(it["body"].get("name"))
        return out
    raise Skip("no bodies recorded")


def sc_body(name, ctx):
    """The rebuild's name for a Fusion body (matched by extent and volume after each step)."""
    got = (ctx.get("names") or {}).get(name)
    if not got and ctx.get("split_part"):
        # 25 Dec: a part split out of an assembly that has one body on each side is that body,
        # even when an earlier step left it a little off (an omitted chamfer): the step check
        # after the step still compares it with Fusion's.
        built = ctx.get("built") or []
        fusion = [b for b in ctx.get("fusion_bodies") or [] if b.get("solid") is not False]
        if len(built) == 1 and len(fusion) == 1 and fusion[0].get("name") == name:
            got = built[0].get("name")
    if not got:
        raise Skip(f"body {name} has no counterpart in the rebuild")
    return got


def sc_bodies(name, ctx):
    """All rebuilt bodies that make up one Fusion body (several when it is separate lumps)."""
    first = sc_body(name, ctx)
    return (ctx.get("groups") or {}).get(name) or [first]


def rebuilt_of(i, fusion, ctx):
    """The rebuilt bodies of the i-th Fusion body of `fusion` (the bodies before this step).

    By position rather than name where the last pairing allows: every placement of one
    component has bodies of the same names (TopPlate: five LanglochNegativ), and by name they
    all stand for the one paired last."""
    names = ctx.get("names")
    pairs = getattr(names, "pairs", None)
    if pairs is not None and len(pairs) == len(fusion) and pairs[i]:
        return list(pairs[i])
    return sc_bodies(fusion[i].get("name"), ctx)


def _new_or_join(step, ctx):
    """Did this step add a body, or grow/cut an existing one? Fusion's primitives do not say."""
    before = ctx.get("fusion_bodies") or []
    after = step.get("bodies_after")
    if not isinstance(after, list):
        return "new"
    if len(after) > len(before):
        return "new"
    vb = sum(b.get("volume_mm3") or 0 for b in before)
    va = sum(b.get("volume_mm3") or 0 for b in after)
    return "join" if va >= vb else "cut"

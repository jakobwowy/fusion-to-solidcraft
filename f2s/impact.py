# SPDX-License-Identifier: Apache-2.0
"""16 Dec: how much an open step costs, so the work can be ordered by effect as well as count.

Two measures, both from data the run has anyway:

- Editability: a frozen step replaces the bodies it changed with Fusion's geometry. The steps
  after it stay editable; the translated steps before it that built those bodies no longer act
  on the result. `editability` names them per frozen step (`dead_steps`) and sums up how many
  steps with an effect on the bodies stay editable.
- Final deviation: how far the finished rebuild is from Fusion's final bodies (volume, body
  count, the largest offsets and volume differences the last step check names).
"""

import re


def _sig(b):
    bb = b.get("bbox_mm") or []
    return (
        round(b.get("volume_mm3") or 0.0, 3),
        round(b.get("area_mm2") or 0.0, 3),
        b.get("faces"),
        tuple(round(v, 4) for c in bb for v in c),
    )


def _keyed(bodies):
    """{(component, name, n): signature} for the solid bodies of one step (n tells namesakes apart)."""
    out, seen = {}, {}
    for b in bodies or []:
        if not isinstance(b, dict) or b.get("solid") is False:
            continue
        k = (b.get("component"), b.get("name"))
        seen[k] = seen.get(k, 0) + 1
        out[k + (seen[k],)] = _sig(b)
    return out


def changed_bodies(timeline):
    """Per step, the bodies it made or changed (by Fusion's lists before and after it)."""
    prev, out = {}, []
    for s in timeline or []:
        after = s.get("bodies_after")
        if not isinstance(after, list):
            out.append(set())
            continue
        now = _keyed(after)
        out.append({k for k, v in now.items() if prev.get(k) != v})
        prev = now
    return out


def editability(timeline, steps):
    """Annotate each frozen step with the earlier translated steps it makes ineffective.

    steps: the run's step records, in timeline order. -> {"steps_with_effect", "editable",
    "ineffective", "editable_share"}; frozen records get "dead_steps" (timeline indices).
    """
    changed = changed_bodies(timeline)
    if len(changed) != len(steps):
        return None
    dead = set()
    for i, rec in enumerate(steps):
        if rec.get("status") != "frozen":
            continue
        replaced = changed[i]
        if not replaced:
            continue
        lost = [
            j
            for j in range(i)
            if j not in dead and steps[j].get("status") == "translated" and changed[j] & replaced
        ]
        if lost:
            rec["dead_steps"] = [steps[j].get("index", j) for j in lost]
            dead.update(lost)
    effect = [i for i, c in enumerate(changed) if c]
    editable = [i for i in effect if steps[i].get("status") == "translated" and i not in dead]
    return {
        "steps_with_effect": len(effect),
        "editable": len(editable),
        "ineffective": len([i for i in effect if i in dead]),
        "editable_share": round(len(editable) / len(effect), 3) if effect else None,
    }


_OFF = re.compile(r"extent off by ([\d.]+) mm, volume ([\d.]+) vs ([\d.]+) mm3")


def final_deviation(cov):
    """How far the finished rebuild is from Fusion's final bodies. -> dict or None (it matches)"""
    if cov.get("final_bodies_match"):
        return None
    v = cov.get("verify") or {}
    out = {}
    fv, bv = cov.get("fusion_final_volume_mm3"), v.get("volume_mm3")
    if fv and bv is not None:
        out["volume_pct"] = round(100.0 * (bv - fv) / fv, 2)
    fb, bb = cov.get("fusion_final_bodies"), v.get("bodies")
    if fb is not None and bb is not None:
        out["bodies"] = bb - fb
    last = (
        next((s.get("lockstep") for s in reversed(cov.get("steps") or []) if s.get("lockstep")), None) or {}
    )
    off, vol = 0.0, 0.0
    for w in last.get("why") or []:
        m = _OFF.search(w or "")
        if m:
            a, b = float(m.group(2)), float(m.group(3))
            off = max(off, float(m.group(1)))
            if b:
                vol = max(vol, abs(100.0 * (a - b) / b))
    if off:
        out["max_offset_mm"] = round(off, 1)
    if vol:
        out["max_body_volume_pct"] = round(vol, 1)
    if last.get("fusion_bodies") is not None and last.get("matched") is not None:
        out["bodies_unpaired"] = last["fusion_bodies"] - last["matched"]
    return out

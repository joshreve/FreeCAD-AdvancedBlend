# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Score one case in one process, so that a crash costs only that case.

    python -I corpus/worker.py <case> stock|ours|stock-chamfer|checks-chamfer

Prints one line, ``RESULT <json>``. ``run.py`` drives this.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# -I ignores PYTHONPATH, so find FreeCAD the way tests/conftest.py does: from
# FREECAD_BIN (environment variables other than PYTHON* still reach us), else
# the usual Linux install folders.
for _folder in (os.environ.get("FREECAD_BIN"), "/usr/lib/freecad/lib",
                "/usr/lib/freecad-python3/lib"):
    if _folder and os.path.isdir(_folder) and _folder not in sys.path:
        sys.path.append(_folder)


#: ``Part::Fillet``'s and ``Part::Chamfer``'s message for an exception that is
#: not OCCT's own, which on Windows is how an access violation in the kernel
#: arrives (#1822).
FAULTED = "A fatal error occurred when making "


def stock(shape, specs, kind="Fillet"):
    """What a FreeCAD user gets: a Part::Fillet feature, one maker, per-edge radii.

    PartDesign's Fillet behaves the same on the cases checked: both report
    Up-to-date with an invalid shape. ``kind="Chamfer"`` makes a Part::Chamfer
    instead, its distance the case's radius, both sides equal.
    """
    import FreeCAD

    from freecad.blend import geometry

    if any(geometry.is_law(spec) for spec in specs):
        return None, "not expressible"
    doc = FreeCAD.newDocument("corpus")
    try:
        base = doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        feature = doc.addObject("Part::" + kind, kind)
        feature.Base = base
        feature.Edges = [(_index(shape, edge), r, r) for edge, r in specs]
        doc.recompute()
        state = list(feature.State)
        if "Invalid" in state or "Error" in state or feature.Shape.isNull():
            if feature.getStatusString().startswith(FAULTED):
                return None, "fault"
            return None, "failed"
        return feature.Shape.copy(), None
    finally:
        FreeCAD.closeDocument(doc.Name)


def _index(shape, edge):
    for i, candidate in enumerate(shape.Edges, start=1):
        if candidate.isSame(edge):
            return i
    raise ValueError("edge not in shape")


def ours(shape, specs):
    from freecad.blend import strategies

    result, attempts = strategies.solve(shape, specs)
    if result is not None:
        return result, attempts[-1].name
    if attempts and attempts[0].name == "preflight":
        bridged = [a for a in attempts[1:] if a.detail != "not applicable"]
        if not bridged:
            return None, "refused up front"
        return None, "refused up front, %d bridge%s failed" % (
            len(bridged), "s" * (len(bridged) > 1))
    tried = [a for a in attempts if a.detail != "not applicable"]
    return None, "refused after %d tr%s" % (len(tried), "y" if len(tried) == 1 else "ies")


def _suggestions(shape, specs, oracle):
    """What the panel would offer instead, each judged by the oracle."""
    from freecad.blend import bridge

    return [{"recipe": s.recipe, "text": s.text, "faults": oracle.faults(s.shape)}
            for s in bridge.suggest(shape, specs)]


def _treatment(detail):
    """Which bridge recipe built a result: strategy ``bridge_r1`` is R1.

    A plain strategy built it as asked: no treatment.
    """
    if detail and detail.startswith("bridge_r"):
        return "R" + detail[len("bridge_r"):]
    return ""


def chamfers_of(specs):
    """The corpus's requests as chamfers, each its radius as the distance on
    both faces: a radius law or a taper becomes a chamfer whose distance
    follows it (beyond stock, which has no varying chamfer)."""
    from freecad.blend import geometry

    out = []
    for spec in specs:
        if geometry.is_law(spec):
            points = spec[1].points
            out.append((spec[0], geometry.Chamfer(points[0][1], law=geometry.Law(points))))
        elif len(spec) == 3:
            out.append((spec[0], geometry.Chamfer(
                spec[1], law=geometry.Law([(0.0, spec[1]), (1.0, spec[2])]))))
        else:
            out.append((spec[0], geometry.Chamfer(spec[1])))
    return out


def checks_chamfer(shape, specs):
    """This tool's checks on a chamfer, before it makes them: would pre-flight
    refuse it, and does the validator pass stock's ``Part::Chamfer``?"""
    from freecad.blend import feasibility, geometry, validate

    if any(geometry.is_law(spec) for spec in specs):
        return {"detail": "not expressible"}
    chamfers = [(spec[0], geometry.Chamfer(geometry.largest(spec))) for spec in specs]
    refusals, _warnings = feasibility.check(shape, chamfers)
    result, failed = stock(shape, specs, "Chamfer")
    out = {"refused": bool(refusals), "detail": failed}
    if refusals:
        out["refusal"] = refusals[0]["reason"]
    if result is not None:
        verdict = validate.validate(result, source=shape, specs=chamfers)
        out["accepted"] = verdict.ok
        out["reasons"] = verdict.reasons
    return out


def main(name, mode):
    # FreeCAD first: its start-up resets modules imported before it.
    import FreeCAD  # noqa: F401, I001
    import contextlib
    import json
    from corpus import cases, oracle

    shape, specs, _note = cases.build(name)
    if mode == "checks-chamfer":
        print("RESULT " + json.dumps(checks_chamfer(shape, specs)), flush=True)
        return
    if mode == "ours-chamfer":
        specs = chamfers_of(specs)
    if mode == "stock-chamfer":
        result, detail = stock(shape, specs, "Chamfer")
    else:
        result, detail = (stock if mode == "stock" else ours)(shape, specs)
    out = {"edges": len(specs), "detail": detail, "treatment": _treatment(detail)}
    if mode in ("ours", "ours-chamfer") and result is None:
        out["suggestions"] = _suggestions(shape, specs, oracle)
    if result is not None:
        out["faults"] = oracle.faults(result)
        with contextlib.suppress(Exception):
            out["volume_ratio"] = result.Volume / shape.Volume
    print("RESULT " + json.dumps(out), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

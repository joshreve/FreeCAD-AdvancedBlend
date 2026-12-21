# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""The far side of ``isolation``: solve requests in a separate process.

Takes the ``sys.path`` entries it needs as arguments, then reads jobs from
stdin, one JSON object per line, until stdin closes. It stays alive between
jobs, so only the first pays FreeCAD's start-up.

For a ``solve`` job it prints ``START <strategy>`` before each attempt, then
``FAIL <strategy> <why>`` or ``WIN <strategy>`` once a result validates and has
been written as BREP. For a ``suggest`` job it prints ``SUGG <json>`` per
suggestion, its shape written as BREP. Every job ends with ``DONE``. If OCCT
takes this process down, the last START says why.

Only ``sys`` and ``os`` are imported before FreeCAD: its start-up resets modules
imported earlier.
"""
import os
import sys


def _setup(paths):
    for path in reversed(paths):
        if path not in sys.path:
            sys.path.insert(0, path)
    if hasattr(os, "add_dll_directory"):
        for path in paths:
            if os.path.isfile(os.path.join(path, "FreeCAD.pyd")):
                os.add_dll_directory(path)


def _resolve(name):
    import importlib

    if ":" in name:
        module, _, function = name.partition(":")
        return getattr(importlib.import_module(module), function)
    from freecad.blend import strategies
    return getattr(strategies, name)


def _say(line):
    print(line, flush=True)


def _shape(job):
    import Part

    shape = Part.Shape()
    shape.importBrep(job["source"])
    return shape


def decode_specs(shape, edges, radii, laws):
    """Specs from the job's edge indices, radius pairs and laws. A chamfer
    travels in its law's place, as ``["chamfer", d1, d2, first]``."""
    import FreeCAD

    from freecad.blend.geometry import Chamfer, Law

    all_edges = shape.Edges
    laws = laws or [None] * len(edges)
    specs = []
    for i, (r1, r2), law in zip(edges, radii, laws, strict=True):
        if law is not None and law[0] == "chamfer":
            first = FreeCAD.Vector(*law[3]) if law[3] is not None else None
            points = law[4] if len(law) > 4 else None
            specs.append((all_edges[i], Chamfer(law[1], law[2], first,
                                                Law(points) if points else None)))
        elif law is not None:
            specs.append((all_edges[i], Law(law[0], law[1])))
        else:
            specs.append((all_edges[i], r1, r2) if r1 != r2 else (all_edges[i], r1))
    return specs


def encode_specs(shape, specs):
    """``(edges, radii, laws)``: the inverse of :func:`decode_specs`."""
    from freecad.blend import geometry

    edges = []
    for spec in specs:
        edges.append(next(i for i, e in enumerate(shape.Edges) if e.isSame(spec[0])))
    radii = [list(geometry.radii(spec)) for spec in specs]
    laws = [_law(spec) for spec in specs]
    return edges, radii, laws


def _law(spec):
    from freecad.blend import geometry

    if geometry.is_law(spec):
        return [spec[1].points, spec[1].section]
    if geometry.is_chamfer(spec):
        first = spec[1].first
        return ["chamfer", spec[1].distance, spec[1].other,
                None if first is None else [first.x, first.y, first.z],
                spec[1].law.points if spec[1].law else None]
    return None


def _fault(exc):
    """OCCT faulted and FreeCAD caught it: die, as if it had not, so the parent
    records a crash on the running strategy and a fresh worker takes over."""
    from freecad.blend import geometry

    if isinstance(exc, geometry.KernelFault) or geometry.FAULT in str(exc):
        os._exit(3)


def solve(job):
    from freecad.blend import strategies, validate

    shape = _shape(job)
    specs = decode_specs(shape, job["edges"], job["radii"], job.get("laws"))
    for name in job["strategies"]:
        _say("START " + name)
        strategy = _resolve(name)
        if not strategies.applicable(strategy, specs):
            _say("FAIL %s not applicable" % name)
            continue
        try:
            candidate = strategy(shape, specs)
            if candidate is None:
                _say("FAIL %s not applicable" % name)
                continue
            verdict = validate.validate(candidate, source=shape, specs=specs)
        except Exception as exc:
            _fault(exc)
            _say("FAIL %s %s" % (name, str(exc).replace("\n", " ")))
            continue
        if not verdict:
            _say("FAIL %s %s" % (name, "; ".join(verdict.reasons)))
            continue
        candidate.exportBrep(job["result"])
        _say("WIN " + name)
        return


def suggest(job):
    import json

    from freecad.blend import bridge

    shape = _shape(job)
    specs = decode_specs(shape, job["edges"], job["radii"], job.get("laws"))
    for n, offer in enumerate(bridge.suggest(shape, specs, names=job.get("names"))):
        path = os.path.join(os.path.dirname(job["source"]), "suggestion-%d.brep" % n)
        offer.shape.exportBrep(path)
        try:
            edges, radii, laws = encode_specs(shape, offer.specs)
        except StopIteration:
            # Its specs are on the part it changed (a sliver closed up), not
            # on this one: only R5's are read back, and they are on this one.
            edges = radii = laws = None
        _say("SUGG " + json.dumps({
            "recipe": offer.recipe, "text": offer.text, "key": offer.key,
            "covers": offer.edges, "shape": path,
            "edges": edges, "radii": radii, "laws": laws,
        }))


def main():
    _setup(sys.argv[1:])

    import FreeCAD  # noqa: F401, I001
    import json

    jobs = {"solve": solve, "suggest": suggest}
    _say("READY")
    for raw in sys.stdin:
        if not raw.strip():
            continue
        job = json.loads(raw)
        try:
            jobs[job.get("kind", "solve")](job)
        except Exception as exc:
            _fault(exc)
            _say("ERROR " + str(exc).replace("\n", " "))
        _say("DONE")


if __name__ == "__main__":
    main()

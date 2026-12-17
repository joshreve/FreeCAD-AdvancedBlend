"""The far side of ``isolation``: solve one request in a throwaway process.

Takes the ``sys.path`` entries it needs as arguments and a JSON job on stdin.
Prints ``START <strategy>`` before each attempt, then
``FAIL <strategy> <why>`` or ``WIN <strategy>`` once a result validates and has
been written as BREP. If OCCT takes this process down, the last START says why.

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


def main():
    _setup(sys.argv[1:])
    raw = sys.stdin.read()

    import FreeCAD  # noqa: F401, I001
    import json
    import Part

    from freecad.blend import strategies, validate
    from freecad.blend.geometry import Law

    job = json.loads(raw)
    shape = Part.Shape()
    shape.importBrep(job["source"])
    edges = shape.Edges
    laws = job.get("laws") or [None] * len(job["edges"])
    specs = []
    for i, (r1, r2), law in zip(job["edges"], job["radii"], laws, strict=True):
        if law is not None:
            specs.append((edges[i], Law(law[0], law[1])))
        else:
            specs.append((edges[i], r1, r2) if r1 != r2 else (edges[i], r1))

    for name in job["strategies"]:
        print("START " + name, flush=True)
        strategy = _resolve(name)
        if not strategies.applicable(strategy, specs):
            print("FAIL %s not applicable" % name, flush=True)
            continue
        try:
            candidate = strategy(shape, specs)
        except Exception as exc:
            print("FAIL %s %s" % (name, str(exc).replace("\n", " ")), flush=True)
            continue
        if candidate is None:
            print("FAIL %s not applicable" % name, flush=True)
            continue
        verdict = validate.validate(candidate, source=shape, specs=specs)
        if not verdict:
            print("FAIL %s %s" % (name, "; ".join(verdict.reasons)), flush=True)
            continue
        candidate.exportBrep(job["result"])
        print("WIN " + name, flush=True)
        return


if __name__ == "__main__":
    main()

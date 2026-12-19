# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Phase 0 environment probe.

Run against each new FreeCAD release and commit the output to docs/ENVIRONMENT.md.
The installed build is the source of truth: the release-notes wiki blocks
automated fetching, so assumptions get verified here rather than read.

    "C:\\Program Files\\FreeCAD 26.3\\bin\\python.exe" -I tools/probe_env.py

Several checks are GATES. If one comes back differently from the recorded
baseline, the plan is revised before more code is written.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: Observed on FreeCAD 26.3.0 (build 20261203). 1.1.1 differed only in
#: python 3.11.14 and pyside 6.8.3.
BASELINE = {
    "python": "3.13.18",
    "pyside": "6.11.3",
    "makeFillet_overloads": 2,
    "oversized_fillet_is_silently_invalid": True,
    "partfillet_accepts_per_edge_radii": True,
    "meta_persists": True,
}


def _section(title):
    print()
    print(title)
    print("-" * len(title))


def main():
    # FreeCAD must come first: from 26.3, Part lives in lib/ and is only on
    # sys.path once FreeCAD has initialised.
    # isort: off
    import FreeCAD
    import Part
    # isort: on

    findings = {}

    _section("Build")
    version = FreeCAD.Version()
    print("FreeCAD       :", ".".join(version[0:3]), "build", version[3])
    print("Python        :", sys.version.split()[0])
    findings["python"] = sys.version.split()[0]
    try:
        import PySide6
        print("PySide6       :", PySide6.__version__)
        findings["pyside"] = PySide6.__version__
    except ImportError:
        print("PySide6       : not importable")

    occ = getattr(Part, "OCCVersion", None) or getattr(Part, "OCC_VERSION", None)
    print("OpenCASCADE   :", occ or "not reported by Part")
    findings["occt"] = occ

    _section("GATE 1 - fillet API surface")
    doc = (Part.Shape.makeFillet.__doc__ or "")
    # Count distinct parameter lists, not occurrences: 26.3 prepends typed
    # signatures to the legacy docstring, so each form appears twice.
    import re
    overloads = len({
        tuple(p.split(":")[0].strip() for p in args.split(",") if p.strip() not in ("", "/"))
        for args in re.findall(r"makeFillet\(([^)]*)\)", doc)
    })
    print("makeFillet overloads:", overloads)
    print(doc.strip())
    findings["makeFillet_overloads"] = overloads
    if overloads > BASELINE["makeFillet_overloads"]:
        print()
        print(">>> GATE: makeFillet gained an overload. If it accepts a radius law")
        print(">>> or a fillet shape, phase B3 shrinks or disappears. Check it.")

    _section("GATE 2 - does an oversized fillet still return silently invalid?")
    box = Part.makeBox(10, 10, 10)
    try:
        bad = box.makeFillet(6.0, box.Edges)
        silent = not bad.isValid()
        print("r=6.0 on a 10mm box -> returned a shape; isValid() =", bad.isValid())
        findings["oversized_fillet_is_silently_invalid"] = silent
        if not silent:
            print()
            print(">>> GATE: the headline defect is fixed. Re-scope project B toward")
            print(">>> capability (variable radius, G2, face blends) over robustness.")
    except Exception as exc:
        print("r=6.0 raised:", type(exc).__name__, exc)
        findings["oversized_fillet_is_silently_invalid"] = False
        print(">>> GATE: it now raises instead of lying. Re-scope as above.")

    _section("Per-edge radii via the Part::Fillet feature")
    scratch = FreeCAD.newDocument("probe")
    try:
        base = scratch.addObject("Part::Box", "B")
        scratch.recompute()
        fillet = scratch.addObject("Part::Fillet", "F")
        fillet.Base = base
        fillet.Edges = [(1, 2.0, 2.0), (2, 1.0, 4.0)]
        scratch.recompute()
        ok = bool(fillet.Shape.isValid())
        print("mixed per-edge (index, r1, r2):", ok, "| faces", len(fillet.Shape.Faces))
        findings["partfillet_accepts_per_edge_radii"] = ok
    except Exception as exc:
        print("FAILED:", type(exc).__name__, exc)
        findings["partfillet_accepts_per_edge_radii"] = False
    finally:
        FreeCAD.closeDocument(scratch.Name)

    _section("GATE 3 - toponaming surface available to addons")
    names = sorted(
        m for m in dir(box)
        if "lement" in m.lower() or m in ("mapSubElement", "ElementMap")
    )
    for name in names:
        print("  ", name)
    findings["toponaming_api"] = names
    print()
    print(">>> Confirm getElementMappedName / getElementHistory are the sanctioned")
    print(">>> entry points for stable edge references in 26.3.")

    _section("GATE 4 - Document.Meta round-trip")
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "probe_meta.FCStd")
    scratch = FreeCAD.newDocument("probe_meta")
    scratch.addObject("Part::Box", "Brick")
    scratch.Meta = {"KidsLevel": "2"}
    scratch.recompute()
    scratch.saveAs(path)
    FreeCAD.closeDocument(scratch.Name)
    reopened = FreeCAD.openDocument(path)
    survived = reopened.Meta.get("KidsLevel") == "2"
    print("Meta survives save/load:", survived, reopened.Meta)
    findings["meta_persists"] = survived
    FreeCAD.closeDocument(reopened.Name)
    os.remove(path)

    _section("Comparison against the recorded baseline")
    drift = False
    for key, expected in BASELINE.items():
        actual = findings.get(key)
        same = actual == expected
        drift = drift or not same
        print("%-42s %-10s %s" % (
            key, "same" if same else "CHANGED",
            "" if same else "(%r -> %r)" % (expected, actual),
        ))

    print()
    if drift:
        print("Baseline drift detected. Revise the plan before writing more code.")
    else:
        print("No drift from the recorded baseline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

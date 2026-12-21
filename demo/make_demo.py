# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Build the demo documents: the corpus's harder blends, before and after,
as fillets and as chamfers.

Each row is one corpus case (``corpus/cases.py``): the part as it was, with
the edges asked for drawn in red; what stock FreeCAD's Part Fillet (or Part
Chamfer) makes of it; and what freecad-blend makes of it. The last is the
feature the panel would write (an AdvancedBlend, or a plain Part Fillet or
Part Chamfer where one does), so it can be opened and edited like any other.

Run it as a macro in FreeCAD (open it, then Macro > Execute macro): it
builds ``demo/AdvancedBlend-fillet-demo.FCStd`` and
``demo/AdvancedBlend-chamfer-demo.FCStd`` (or, for one of them, the file
FREECAD_BLEND_DEMO names, the kind FREECAD_BLEND_DEMO_KIND names) in a
separate process, then opens and colours them. Headless, with a Python that
can ``import FreeCAD`` (FreeCAD's own, or FREECAD_BIN set), it builds one
document uncoloured::

    python -I demo/make_demo.py [--chamfer] [out.FCStd]

Building takes about a minute each: every blend is solved, then built by
its feature. Stock's own outcome comes from the corpus worker, in a process
of its own, as one case's Part Fillet takes the kernel down.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
_bin = os.environ.get("FREECAD_BIN")
if _bin and os.path.isdir(_bin) and _bin not in sys.path:
    sys.path.append(_bin)

# FreeCAD first: its start-up resets modules imported before it.
import FreeCAD  # noqa: E402, I001
import json  # noqa: E402
import subprocess  # noqa: E402

#: The sections, each a title and its cases, in order.
FILLET_SECTIONS = [
    ("Radius laws and G2 sections: stock FreeCAD cannot express them", [
        "law-bulge", "law-ramp-concave", "g2-box-all-edges", "g2-law-l-bracket",
        "law-on-a-circle", "law-on-a-spline-outline", "law-on-a-wavy-wall",
        "law-at-leaning-walls", "law-into-a-boss", "g2-corner-into-a-boss",
        "law-into-a-rounded-upright", "g2-on-a-three-walled-point",
        "law-into-a-three-walled-dent", "g2-boss-root", "law-through-a-hole",
    ]),
    ("Stock FreeCAD fails or is silently invalid: freecad-blend builds it as asked", [
        "boss-root-oversized", "slot-near-edge", "boss-near-edge", "hole-near-corner",
        "hole-through-edge", "hole-through-wall-foot", "hole-by-a-wall-foot",
        "hole-by-a-boss-root", "wall-foot-oversized", "pocket-one-floor-edge-oversized",
        "occt-1701-equal-radius",
    ]),
    ("Stock FreeCAD fails: freecad-blend offers a change to the part, accepted here", [
        "rib-top", "slot-floor-overlap", "occt-1822-oversized", "plate-hole-near-edge",
        "step-sliver", "shell-outer-through-wall", "box-all-edges-oversized",
    ]),
]

#: The chamfer demo's: each request as a chamfer of the case's radius (a
#: radius law, a chamfer whose distance follows it).
CHAMFER_SECTIONS = [
    ("Chamfers that vary along the edge: stock FreeCAD cannot express them", [
        "law-bulge", "law-ramp-concave", "g2-law-l-bracket", "law-on-a-circle",
        "law-on-a-spline-outline", "law-on-a-wavy-wall", "law-at-leaning-walls",
        "law-into-a-boss", "law-into-a-rounded-upright", "law-into-a-three-walled-dent",
        "law-at-a-corner", "law-through-a-hole",
    ]),
    ("Stock FreeCAD fails or is silently invalid: freecad-blend builds the chamfer as asked", [
        "rounded-slab-top", "filleted-box-all-edges", "l-bracket-unsplit", "box-tiny-radius",
        "top-into-a-tangent-boss", "slot-near-edge", "boss-near-edge", "hole-near-corner",
        "hole-through-edge", "hole-through-wall-foot", "hole-by-a-wall-foot",
        "hole-by-a-boss-root", "plate-hole-near-edge",
    ]),
    ("Stock FreeCAD fails: freecad-blend offers a change to the chamfer, accepted here", [
        "rib-top", "polygon-uprights", "faceted-arch-creases", "step-sliver",
        "wall-foot-oversized", "pocket-floor-oversized", "box-all-edges-oversized",
        "rounded-slab-top-oversized", "occt-1822-oversized",
    ]),
]

#: Per kind: its sections, the corpus worker's mode for stock, stock's
#: feature by name, and the file it is saved as.
KINDS = {
    "fillet": (FILLET_SECTIONS, "stock", "Part Fillet", "AdvancedBlend-fillet-demo.FCStd"),
    "chamfer": (CHAMFER_SECTIONS, "stock-chamfer", "Part Chamfer",
                "AdvancedBlend-chamfer-demo.FCStd"),
}

#: Suggestions in the order the demo prefers them: the exact recipe first, the
#: radius eased where it does not fit (R5) last.
PREFERRED = ("R1", "R4", "R2", "R3", "R6", "R5")

#: How each strategy built a result: its 3D label, and its name in the tree.
HOW = {
    "surface_built": ("cross-sections", "built from cross-sections"),
    "rejoined": ("R1", "R1: the hole set aside, the edge blended whole, the hole cut again"),
    "bridge_r1": ("R1", "R1: the hole or boss set aside, blended, put back"),
    "bridge_r2": ("R2", "R2: blended against extended faces"),
    "bridge_r3": ("R3", "R3: run off the cliff edge"),
    "pre_healed": ("merged", "split faces merged first, then blended"),
}

#: What a stock outcome means: its 3D label, and its name in the tree
#: (after the stock feature's name).
STOCK = {
    "valid": ("valid", "valid"),
    "failed": ("fails", "fails (recompute it to see the error)"),
    "SILENTLY-INVALID": ("invalid solid", "reports success, but the solid is invalid"),
    "CRASH": ("crashes", "crashes the geometry kernel (not built here)"),
    "n/a": ("cannot", "cannot take a radius law or a G2 section"),
}
CANNOT_VARY = "cannot vary a chamfer along its edge"

#: Cases across a line of the grid.
ACROSS = 3

#: A stock result whose box is this many times its part's is hidden: an
#: invalid solid can spike far past the part, and would fill the view.
SPIKES = 1.5

#: Cases whose stock fillet is not built: shown, it hangs FreeCAD 26.3's
#: display (measured; it reports success with an invalid solid).
HANGS = {"rib-top"}

#: Stock chamfers whose box is the part's, but drawn spike far past it, out
#: where the bounding box cannot see (measured in the 26.3 view).
DRAWN_SPIKES = {"rounded-slab-top-oversized"}

#: What each object is, in its Label2, for the colours.
BEFORE, EDGES, BASE, STOCK_RESULT, BUILT, ACCEPTED = (
    "before", "edges asked for", "base", "stock FreeCAD", "freecad-blend, as asked",
    "freecad-blend, a suggestion accepted")

COLOURS = {  # shape colour, transparency
    BEFORE: ((0.75, 0.75, 0.78), 0),
    STOCK_RESULT: ((0.95, 0.45, 0.45), 20),
    BUILT: ((0.35, 0.75, 0.45), 0),
    ACCEPTED: ((0.95, 0.7, 0.3), 0),
}
RED = (0.85, 0.1, 0.1)


def _python():
    from freecad.blend import isolation
    return isolation.python_executable()


def _env():
    env = dict(os.environ)
    env.setdefault("FREECAD_BIN", os.path.join(FreeCAD.getHomePath(), "bin"))
    return env


def stock_outcome(name, mode="stock"):
    """Stock's outcome for a case, from the corpus worker in its own process."""
    proc = subprocess.run([_python(), "-I", os.path.join(ROOT, "corpus", "worker.py"),
                           name, mode], capture_output=True, text=True, cwd=ROOT,
                          env=_env(), timeout=300)
    for line in proc.stdout.splitlines():
        if line.startswith("RESULT "):
            from corpus import run
            return run._outcome("stock", json.loads(line[len("RESULT "):]))
    return "CRASH"


def _moved(shape, specs, offset):
    """The shape and its specs, moved by ``offset`` (edges found again by index)."""
    index = [next(i for i, e in enumerate(shape.Edges) if e.isSame(spec[0]))
             for spec in specs]
    moved = shape.copy()
    moved.translate(offset)
    return moved, [(moved.Edges[i],) + tuple(spec[1:])
                   for i, spec in zip(index, specs, strict=True)]


def _feature(doc, group, label, kind, shape, visible=True):
    obj = doc.addObject("Part::Feature", "Part")
    obj.Label = "%s (%s)" % (group.Label, label)
    obj.Label2 = kind
    obj.Shape = shape
    obj.Visibility = visible
    group.addObject(obj)
    return obj


def _note(doc, group, text, position, label):
    """A short 3D label; ``label``, its name in the tree, says it in full."""
    note = doc.addObject("App::Annotation", "Note")
    # Named for its case: FreeCAD numbers labels that repeat ("fails001").
    note.Label = label if label.startswith(group.Label) else "%s: %s" % (group.Label, label)
    note.LabelText = text
    note.Position = position
    group.addObject(note)
    return note


def _ours(shape, specs, case, chamfer=False):
    """What the panel would write: ``(specs, accept, attempts, short, long)``,
    or ``None``. A suggestion is the one the case accepts, exact recipes first."""
    from freecad.blend import bridge, strategies

    result, attempts = strategies.solve(shape, specs)
    if result is not None:
        name = attempts[-1].name
        return (specs, "", attempts) + HOW.get(name, (name, "built as asked (%s)" % name))
    accepts = case.labels(chamfer)[1]
    offered = [s for s in bridge.suggest(shape, specs) if s.recipe in accepts]
    if not offered:
        return None
    best = min(offered, key=lambda s: PREFERRED.index(s.recipe)
               if s.recipe in PREFERRED else len(PREFERRED))
    short = "%s accepted" % best.recipe
    label = "suggested and accepted, %s: %s" % (best.recipe, best.text)
    if best.key == "fit":  # the panel takes the eased radii as the rows
        result, attempts = strategies.solve(shape, best.specs)
        return None if result is None else (best.specs, "", attempts, short, label)
    return specs, best.key, [], short, label


def build(path, kind="fillet"):
    """Build the ``kind`` document headless and save it at ``path``."""
    import concurrent.futures

    import Part

    from corpus import cases, worker
    from freecad.blend import feature

    sections, mode, stock_name, _file = KINDS[kind]
    chamfer = kind == "chamfer"
    v = FreeCAD.Vector
    names = [n for _title, section in sections for n in section]
    with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 4) // 2)) as pool:
        stocks = dict(zip(names, pool.map(lambda n: stock_outcome(n, mode), names),
                          strict=True))
    doc = FreeCAD.newDocument("AdvancedBlend%sDemo" % kind.capitalize())
    doc.Comment = ("freecad-blend %s demo, built by demo/make_demo.py from corpus/cases.py"
                   % kind)
    doc.License = "LGPL-2.1-or-later"  # as the repository; FreeCAD's default reserves all
    doc.LicenseURL = "https://spdx.org/licenses/LGPL-2.1-or-later.html"
    y = 0.0
    for number, (title, section) in enumerate(sections, start=1):
        part = doc.addObject("App::DocumentObjectGroup", "Section")
        part.Label = "%d. %s" % (number, title)
        _note(doc, part, [part.Label], v(0, y, 0), part.Label)
        y += 45.0
        x, deepest = 0.0, 0.0
        for count, name in enumerate(section):
            if count and count % ACROSS == 0:
                x, y, deepest = 0.0, y + 1.5 * deepest + 40.0, 0.0
            FreeCAD.Console.PrintMessage("demo: %s\n" % name)
            case = cases.CASES[cases.names().index(name)]
            shape, specs, note = cases.build(name)
            if chamfer:
                specs = worker.chamfers_of(specs)
            box = shape.BoundBox
            pitch = box.XLength + max(15.0, 0.5 * box.XLength)
            lift = box.ZLength + 3.0
            row = doc.addObject("App::DocumentObjectGroup", "Case")
            row.Label = name
            part.addObject(row)

            def at(column, shape=shape, specs=specs, box=box, pitch=pitch, x=x, y=y):
                return _moved(shape, specs, v(x + column * pitch - box.XMin, y - box.YMin,
                                              -box.ZMin))

            before, asked = at(0)
            _feature(doc, row, "before", BEFORE, before)
            _feature(doc, row, "edges asked for", EDGES,
                     Part.Compound([spec[0] for spec in asked]))
            _note(doc, row, [name], v(x, y, lift), note)

            outcome = stocks[name]
            short, says = STOCK.get(outcome, (outcome, outcome))
            if chamfer and outcome == "n/a":
                says = CANNOT_VARY
            says = "%s: %s" % (stock_name, says)
            if name in HANGS and not chamfer:
                short = "hangs FreeCAD"
                says += "; shown, it hangs FreeCAD, so it is not built here"
            elif outcome in ("failed", "SILENTLY-INVALID", "valid"):
                base, moved = at(1)
                stock_base = _feature(doc, row, "stock base", BASE, base, visible=False)
                fillet = feature._native_fillet(doc, stock_base, moved, "StockFillet")
                fillet.Label = "%s (stock FreeCAD)" % name
                fillet.Label2 = STOCK_RESULT
                row.addObject(fillet)
                if (chamfer and name in DRAWN_SPIKES) or (
                        not fillet.Shape.isNull() and fillet.Shape.BoundBox.DiagonalLength
                        > SPIKES * base.BoundBox.DiagonalLength):
                    fillet.Visibility = False
                    short += " (hidden: it spikes far past the part)"
                    says += "; hidden, as it spikes far past the part: show it to see"
            _note(doc, row, ["stock: " + short], v(x + pitch, y, lift), says)

            base, moved = at(2)
            made = _ours(base, moved, case, chamfer)
            if made is None:
                _note(doc, row, ["freecad-blend: none"], v(x + 2 * pitch, y, lift),
                      "freecad-blend: no result (see corpus/%sRESULTS.md)"
                      % ("CHAMFER-" if chamfer else ""))
            else:
                used, accept, attempts, short, label = made
                ours_base = _feature(doc, row, "base", BASE, base, visible=False)
                blend = feature.write(doc, ours_base, used, attempts, name="Blend",
                                      accept=accept)
                blend.Label = "%s (freecad-blend)" % name
                blend.Label2 = ACCEPTED if label.startswith("suggested") else BUILT
                row.addObject(blend)
                _note(doc, row, ["freecad-blend: " + short], v(x + 2 * pitch, y, lift),
                      "freecad-blend: " + label)
            x += 3 * pitch + max(40.0, pitch)
            deepest = max(deepest, box.YLength)
        y += deepest + 45.0
    doc.saveAs(path)
    FreeCAD.Console.PrintMessage("demo: saved %s\n" % path)
    FreeCAD.closeDocument(doc.Name)


def colour(doc):
    """Colour the demo's objects by what each is (its Label2)."""
    for obj in doc.Objects:
        view = getattr(obj, "ViewObject", None)
        if view is None:
            continue
        if obj.TypeId == "App::Annotation":
            view.FontSize = 14
        elif obj.Label2 == EDGES:
            view.LineColor = view.PointColor = RED
            view.LineWidth = view.PointSize = 5
        elif obj.Label2 in COLOURS:
            view.ShapeColor, view.Transparency = COLOURS[obj.Label2]
        if obj.Label2 == BASE:
            view.Visibility = False


def main_gui(path, kind="fillet"):
    """Build in a process of its own, then open, colour and save."""
    import FreeCADGui

    flags = ["--chamfer"] if kind == "chamfer" else []
    proc = subprocess.run([_python(), "-I", os.path.abspath(__file__), *flags, path],
                          capture_output=True, text=True, cwd=ROOT, env=_env())
    if proc.returncode != 0 or not os.path.isfile(path):
        FreeCAD.Console.PrintError("demo: the build failed:\n%s\n" % proc.stderr[-2000:])
        return None
    doc = FreeCAD.openDocument(path)
    colour(doc)
    doc.save()
    FreeCADGui.SendMsgToActiveView("ViewFit")
    FreeCADGui.activeDocument().activeView().viewIsometric()
    FreeCAD.Console.PrintMessage("demo: coloured and saved %s\n" % path)
    return doc


if FreeCAD.GuiUp:
    _only = os.environ.get("FREECAD_BLEND_DEMO_KIND")
    for _kind in ([_only] if _only else list(KINDS)):
        main_gui((os.environ.get("FREECAD_BLEND_DEMO") if _only else None)
                 or os.path.join(HERE, KINDS[_kind][3]), _kind)
    if os.environ.get("FREECAD_BLEND_DEMO_EXIT"):
        os._exit(0)
elif __name__ == "__main__":
    _args = sys.argv[1:]
    _kind = "chamfer" if "--chamfer" in _args else "fillet"
    _args = [a for a in _args if a != "--chamfer"]
    build(os.path.abspath(_args[0]) if _args else os.path.join(HERE, KINDS[_kind][3]), _kind)

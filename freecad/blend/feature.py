"""Writing a solved blend back into a document.

Same instinct as the kids addon: **prefer native object types**. A
``Part::Fillet`` accepts per-edge ``(index, r1, r2)``, so whenever the solver
succeeded with a plain all-at-once build, the result can be stored as a native,
fully parametric fillet that needs no addon code to reopen.

Only when a non-trivial strategy was required does the result need a custom
object, an ``AdvancedBlend`` (``advanced.py``), and that carries the same cost
the kids addon rejected: opened without this addon, a FeaturePython goes
non-parametric. The difference is that here there is no native type capable of
expressing the recipe, so the trade is explicit rather than accidental - and
the fallback still preserves geometry.

Both follow renumbered edges through toponaming. When an upstream change
*splits* an edge, ``Part::Fillet`` errors and keeps showing its old shape, while
an AdvancedBlend finds the pieces and carries on.
"""

from freecad.blend import geometry

NATIVE_STRATEGY = "all_at_once"


def write(doc, base, specs, attempts, name="Blend", native=True, accept=""):
    """Store a solved blend. Returns the created object.

    ``specs`` is the ``(edge, radius)`` or ``(edge, r1, r2)`` list;
    ``attempts`` the solver's record. ``accept`` names an approximate bridge
    the person chose (``bridge.MAKERS``), which only an AdvancedBlend can hold.
    """
    strategy = attempts[-1].name if attempts else None

    if native and strategy == NATIVE_STRATEGY and not accept:
        obj = _native_fillet(doc, base, specs, name)
    else:
        from freecad.blend import advanced

        obj = advanced.create(doc, base, specs, attempts, name, accept=accept)
    _hide(base)
    return obj


def _hide(base):
    view = getattr(base, "ViewObject", None)
    if view is not None:
        view.Visibility = False


def _edge_index(base, edge):
    for index, candidate in enumerate(base.Shape.Edges, start=1):
        if candidate.isSame(edge):
            return index
    raise ValueError("edge does not belong to the base object")


def _native_fillet(doc, base, specs, name):
    """A real Part::Fillet - parametric, and readable by stock FreeCAD."""
    fillet = doc.addObject("Part::Fillet", name)
    fillet.Base = base
    fillet.Edges = [
        (_edge_index(base, spec[0]),) + tuple(geometry.radii(spec)) for spec in specs
    ]
    doc.recompute()
    return fillet



#: Why a bridge has no stock counterpart, for "Expand to features".
NO_NATIVE = {
    "bridge_r1": "stock FreeCAD has no feature that suppresses a hole or boss "
                 "(Part Defeaturing is a one-off command, not a parametric object)",
    "bridge_r2": "the blend is built from cross-sections against extended faces, "
                 "which no stock fillet does",
    "bridge_r3": "stock fillets have no cliff edge option",
    "surface_built": "the blend is built from cross-sections (a law, a G2 "
                     "section, or past what OCCT's fillet takes)",
}


def expand(blend):
    """Turn an AdvancedBlend into stock features, where they can express it.

    Returns ``(object, None)`` with the new ``Part::Fillet``, or ``(None, why)``
    when stock FreeCAD has nothing that builds the same result. Only a blend
    OCCT's fillet built as asked, in one go, has a stock counterpart; every
    bridge and the surface builder say why not.
    """
    if getattr(blend, "Accept", ""):
        return None, ("the blend uses a bridge you accepted (%s), which stock FreeCAD "
                      "cannot build" % blend.Accept)
    if blend.Strategy in NO_NATIVE:
        return None, NO_NATIVE[blend.Strategy]
    if blend.Strategy != NATIVE_STRATEGY:
        return None, ("it was built in passes ('%s'); a single Part::Fillet fails here"
                      % blend.Strategy)
    from freecad.blend import advanced

    base, names = advanced._link(blend)
    edges, _notes, _recovered = advanced.resolve(base.Shape, names, blend.Fingerprints)
    specs = advanced._specs(blend, edges)
    if any(geometry.is_law(spec) for spec in specs):
        return None, "a radius law or G2 section has no stock counterpart"
    doc = blend.Document
    fillet = _native_fillet(doc, base, specs, blend.Name + "Fillet")
    if "Invalid" in fillet.State or not fillet.Shape.isValid():
        doc.removeObject(fillet.Name)
        return None, "a Part::Fillet with the same edges does not build a valid result"
    for parent in blend.InList:
        parent.replaceObject(blend, fillet)
    label = blend.Label
    doc.removeObject(blend.Name)
    fillet.Label = label
    doc.recompute()
    return fillet, None

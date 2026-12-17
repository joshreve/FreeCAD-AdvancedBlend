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


def write(doc, base, specs, attempts, name="Blend", native=True):
    """Store a solved blend. Returns the created object.

    ``specs`` is the ``(edge, radius)`` or ``(edge, r1, r2)`` list;
    ``attempts`` the solver's record.
    """
    strategy = attempts[-1].name if attempts else None

    if native and strategy == NATIVE_STRATEGY:
        obj = _native_fillet(doc, base, specs, name)
    else:
        obj = _recorded_blend(doc, base, specs, attempts, name)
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


def _recorded_blend(doc, base, specs, attempts, name):
    """Fallback: an AdvancedBlend, which re-solves with the same strategy search.

    Opened without this addon it is a plain ``Part::FeaturePython`` whose shape
    is stored in the file, so the geometry survives anywhere.
    """
    from freecad.blend import advanced

    return advanced.create(doc, base, specs, attempts, name)

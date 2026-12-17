"""Writing a solved blend back into a document.

Same instinct as the kids addon: **prefer native object types**. A
``Part::Fillet`` accepts per-edge ``(index, r1, r2)``, so whenever the solver
succeeded with a plain all-at-once build, the result can be stored as a native,
fully parametric fillet that needs no addon code to reopen.

Only when a non-trivial strategy was required does the result need a custom
object, and that carries the same cost the kids addon rejected: opened without
this addon, a FeaturePython goes non-parametric. The difference is that here
there is no native type capable of expressing the recipe, so the trade is
explicit rather than accidental - and the fallback still preserves geometry.
"""

from freecad.blend import geometry

NATIVE_STRATEGY = "all_at_once"


def write(doc, base, specs, attempts, name="Blend"):
    """Store a solved blend. Returns the created object.

    ``specs`` is the ``(edge, radius)`` or ``(edge, r1, r2)`` list; ``attempts`` the solver's record.
    """
    strategy = attempts[-1].name if attempts else None

    if strategy == NATIVE_STRATEGY:
        return _native_fillet(doc, base, specs, name)
    return _recorded_blend(doc, base, specs, attempts, name)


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
    """Fallback: a plain shape feature plus the recipe that produced it.

    ``Part::Feature`` is a native type, so the geometry survives anywhere. The
    recipe rides along as dynamic properties, which is what lets this addon
    rebuild it parametrically when it *is* installed.
    """
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = attempts[-1].shape

    obj.addProperty("App::PropertyString", "BlendStrategy", "Blend",
                    "Strategy that produced this result")
    obj.BlendStrategy = attempts[-1].name

    obj.addProperty("App::PropertyIntegerList", "BlendEdges", "Blend",
                    "Edge indices of the base shape")
    obj.BlendEdges = [_edge_index(base, spec[0]) for spec in specs]

    obj.addProperty("App::PropertyFloatList", "BlendRadii", "Blend",
                    "Radius per edge, at its start")
    obj.BlendRadii = [geometry.radii(spec)[0] for spec in specs]
    obj.addProperty("App::PropertyFloatList", "BlendEndRadii", "Blend",
                    "Radius per edge, at its end")
    obj.BlendEndRadii = [geometry.radii(spec)[1] for spec in specs]

    obj.addProperty("App::PropertyLink", "BlendBase", "Blend",
                    "Shape this blend was applied to")
    obj.BlendBase = base

    doc.recompute()
    return obj

"""``AdvancedBlend``: a parametric blend that re-solves on every recompute.

Its edges are a ``PropertyLinkSub``, which FreeCAD's toponaming keeps pointing
at the same edges when an upstream change renumbers them. When an upstream
change *splits* an edge, that link can only mark it missing (``?Edge10``); and
``Part::Fillet`` in the same situation silently fillets whatever now has the
old number. So each edge also keeps a fingerprint - five points along it - and
a lost edge is found again as the pieces lying on that curve, with a note in
``Diagnostics`` saying so.

Opened without this addon, it is a plain ``Part::FeaturePython`` whose shape is
stored in the file: the geometry survives, it just stops being parametric.

``execute()`` never touches Qt.
"""
from freecad.blend import geometry

TYPE = "Blend::AdvancedBlend"
SECTIONS = ["Circular", "Smooth (G2)"]
SAMPLES = 5


def create(doc, base, specs, attempts=None, name="Blend"):
    """Add an AdvancedBlend over ``base`` for ``specs``. Returns the object."""
    obj = doc.addObject("Part::FeaturePython", name)
    AdvancedBlend(obj)
    obj.Edges = (base, [_edge_name(base.Shape, spec[0]) for spec in specs])
    obj.Radii = [geometry.radii(spec)[0] for spec in specs]
    obj.EndRadii = [geometry.radii(spec)[1] for spec in specs]
    obj.Laws = [spec[1].format() if geometry.is_law(spec) else "" for spec in specs]
    if any(geometry.is_law(spec) and spec[1].section == geometry.G2 for spec in specs):
        obj.Section = SECTIONS[1]
    if attempts:
        obj.Strategy = attempts[-1].name
    _attach_view(obj)
    doc.recompute()
    return obj


def _edge_name(shape, edge):
    for index, candidate in enumerate(shape.Edges, start=1):
        if candidate.isSame(edge):
            return "Edge%d" % index
    raise ValueError("edge does not belong to the base object")


def _attach_view(obj):
    try:
        import FreeCAD
        if not FreeCAD.GuiUp:
            return
        from freecad.blend import viewproviders
        viewproviders.ViewProviderAdvancedBlend(obj.ViewObject)
    except Exception:
        pass


class AdvancedBlend:
    """The proxy. Holds no state of its own: everything is in properties."""

    def __init__(self, obj):
        obj.Proxy = self
        self._ensure_properties(obj)

    @staticmethod
    def _ensure_properties(obj):
        def add(kind, name, doc, mode=0):
            if name not in obj.PropertiesList:
                obj.addProperty(kind, name, "Blend", doc)
                if mode:
                    obj.setEditorMode(name, mode)

        add("App::PropertyLinkSub", "Edges", "The base object and the edges to blend")
        add("App::PropertyFloatList", "Radii", "Radius per edge, at its start")
        add("App::PropertyFloatList", "EndRadii",
            "Radius per edge, at its end; equal to Radii for a constant blend")
        add("App::PropertyStringList", "Laws",
            "Radius law per edge, as t:radius pairs (\"0:1, 0.5:3, 1:1\"); "
            "empty uses Radii and EndRadii")
        if "Section" not in obj.PropertiesList:
            obj.addProperty("App::PropertyEnumeration", "Section", "Blend",
                            "Cross-section: a rolling ball, or curvature-continuous (G2)")
            obj.Section = SECTIONS
            obj.Section = SECTIONS[0]
        add("App::PropertyString", "Strategy",
            "Strategy that built the last result; tried first next time", 1)
        add("App::PropertyString", "Diagnostics", "What happened on the last recompute", 1)
        add("App::PropertyVectorList", "Fingerprints",
            "Points along each edge, to find it again if an upstream change splits it", 2)

    def onDocumentRestored(self, obj):
        self._ensure_properties(obj)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def execute(self, obj):
        from freecad.blend import strategies

        base, names = _link(obj)
        shape = base.Shape
        edges, notes, recovered = resolve(shape, names, obj.Fingerprints)
        specs = _specs(obj, edges)

        result, attempts = strategies.solve(shape, specs, strategies=_order(obj.Strategy))
        if result is None:
            obj.Diagnostics = "\n".join(notes + [strategies.explain(attempts)])
            raise RuntimeError(strategies.explain(attempts))

        warnings = attempts[-1].verdict.metrics.get("warnings", [])
        obj.Shape = result
        obj.Strategy = attempts[-1].name
        obj.Fingerprints = _fingerprints(obj.Fingerprints, names, edges, recovered)
        obj.Diagnostics = "\n".join(
            notes + [w["reason"] for w in warnings]
            + ["Built with '%s' after %d attempt(s)." % (attempts[-1].name, len(attempts))])


def _link(obj):
    if not obj.Edges:
        raise RuntimeError("no edges to blend")
    base, names = obj.Edges
    if base is None:
        raise RuntimeError("the base object is missing")
    return base, list(names)


def _specs(obj, edges):
    radii = list(obj.Radii)
    ends = list(obj.EndRadii) or radii
    laws = list(getattr(obj, "Laws", []))
    section = geometry.G2 if getattr(obj, "Section", SECTIONS[0]) == SECTIONS[1] \
        else geometry.CIRCULAR
    specs = []
    for (index, edge) in edges:
        r1 = radii[index] if index < len(radii) else radii[-1]
        r2 = ends[index] if index < len(ends) else r1
        text = laws[index] if index < len(laws) else ""
        law = geometry.Law.parse(text, section)
        if law is None and section == geometry.G2:
            law = geometry.Law([(0.0, r1), (1.0, r2)], section)
        if law is not None:
            specs.append((edge, law))
        else:
            specs.append((edge, r1) if abs(r1 - r2) < 1e-12 else (edge, r1, r2))
    return specs


def _order(preferred):
    """The solver's order, with the strategy that worked last time first."""
    from freecad.blend import strategies

    order = list(strategies.ORDER)
    for strategy in order:
        if strategy.__name__ == preferred:
            order.remove(strategy)
            order.insert(0, strategy)
            break
    return tuple(order)


def resolve(shape, names, fingerprints):
    """``([(spec_index, edge)], notes, recovered_indices)`` for ``names``.

    A name the link could not keep (``?Edge10``, or past the last edge) is found
    again from its fingerprint: the edges now lying along its old curve.
    """
    edges = []
    notes = []
    recovered = set()
    for index, name in enumerate(names):
        edge = _by_name(shape, name)
        if edge is not None:
            edges.append((index, edge))
            continue
        pieces = _by_fingerprint(shape, fingerprints[index * SAMPLES:(index + 1) * SAMPLES])
        if not pieces:
            raise RuntimeError(
                "%s is gone: an upstream change removed it, and nothing now lies "
                "where it was. Pick the edges again." % _plain(name))
        edges += [(index, piece) for piece in pieces]
        recovered.add(index)
        notes.append(
            "%s was %s by an upstream change; blending the %d piece%s along it."
            % (_plain(name), "split" if len(pieces) > 1 else "renumbered",
               len(pieces), "s" if len(pieces) > 1 else ""))
    return edges, notes, recovered


def _plain(name):
    return name.lstrip("?").split(";")[-1] or name


def _by_name(shape, name):
    if name.startswith("?") or not name.startswith("Edge"):
        return None
    try:
        number = int(name[4:])
    except ValueError:
        return None
    if 1 <= number <= len(shape.Edges):
        return shape.Edges[number - 1]
    return None


def _by_fingerprint(shape, points):
    if len(points) < SAMPLES:
        return []
    import Part

    curve = Part.BSplineCurve()
    try:
        curve.interpolate(points)
    except Exception:
        return []
    return geometry.locate(shape, curve.toShape(), tolerance=1e-4)


def _fingerprints(old, names, edges, recovered):
    """Five points along each named edge, in name order.

    An edge found by its name is sampled afresh. One recovered from its
    fingerprint keeps the old points: the pieces may not even touch (a hole
    through the middle), and the old curve is still what they came from.
    """
    by_index = {}
    for (index, edge) in edges:
        by_index.setdefault(index, []).append(edge)
    points = []
    for index in range(len(names)):
        previous = list(old[index * SAMPLES:(index + 1) * SAMPLES])
        pieces = by_index.get(index, [])
        if index in recovered and len(previous) == SAMPLES:
            points += previous
        elif len(pieces) == 1:
            edge = pieces[0]
            first, last = edge.FirstParameter, edge.LastParameter
            points += [edge.valueAt(first + (last - first) * i / (SAMPLES - 1))
                       for i in range(SAMPLES)]
        else:
            points += previous if len(previous) == SAMPLES else [_origin()] * SAMPLES
    return points


def _origin():
    import FreeCAD
    return FreeCAD.Vector()

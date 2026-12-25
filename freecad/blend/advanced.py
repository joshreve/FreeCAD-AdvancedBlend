# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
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
KINDS = ["Fillet", "Chamfer", "Face to face"]
SAMPLES = 5


def create(doc, base, specs, attempts=None, name="Blend", accept="", angles=None):
    """Add an AdvancedBlend over ``base`` for ``specs``. Returns the object.

    Opened without this addon it is a plain ``Part::FeaturePython`` whose shape
    is stored in the file, so the geometry survives anywhere. ``accept`` is an
    approximate bridge the person chose (see ``bridge.accepted``). For
    chamfers, ``angles`` gives each one asked for by distance and angle its
    angle in degrees (0 for one asked by distances), kept so the second
    distance follows the faces when an upstream change turns them.
    """
    obj = doc.addObject("Part::FeaturePython", name)
    AdvancedBlend(obj)
    obj.Edges = (base, [_edge_name(base.Shape, spec[0]) for spec in specs])
    if specs and all(geometry.is_chamfer(spec) for spec in specs):
        obj.Kind = KINDS[1]
        write_chamfers(obj, base.Shape, [spec[1] for spec in specs],
                       [spec[0] for spec in specs], angles)
        if attempts:
            obj.Strategy = attempts[-1].name
        obj.Accept = accept
        _attach_view(obj)
        doc.recompute()
        return obj
    obj.Radii = [geometry.radii(spec)[0] for spec in specs]
    obj.EndRadii = [geometry.radii(spec)[1] for spec in specs]
    obj.Laws = [spec[1].format() if geometry.is_law(spec) else "" for spec in specs]
    if any(geometry.is_law(spec) and spec[1].section == geometry.G2 for spec in specs):
        obj.Section = SECTIONS[1]
    if attempts:
        obj.Strategy = attempts[-1].name
    obj.Accept = accept
    _attach_view(obj)
    doc.recompute()
    return obj


def create_faces(doc, base, names, size, name="FaceBlend"):
    """Add an AdvancedBlend between two faces of ``base`` (``names``, "FaceN")
    at ``size``: a radius, or a ``geometry.Law`` along the blend. Returns it.

    The two faces sit in ``Edges`` as edges do for the other kinds: the same
    link, so toponaming keeps them through upstream renumbering."""
    obj = doc.addObject("Part::FeaturePython", name)
    AdvancedBlend(obj)
    obj.Kind = KINDS[2]
    obj.Edges = (base, list(names))
    write_face_size(obj, size)
    _attach_view(obj)
    doc.recompute()
    return obj


def write_face_size(obj, size):
    law = size if isinstance(size, geometry.Law) else None
    first = law.at(0.0) if law else float(size)
    obj.Radii = [first]
    obj.EndRadii = [law.at(1.0) if law else first]
    obj.Laws = [law.format() if law else ""]
    obj.Section = SECTIONS[1] if law and law.section == geometry.G2 else SECTIONS[0]


def face_size(obj):
    """The size a face-to-face blend is asked for: a radius or a law."""
    section = geometry.G2 if obj.Section == SECTIONS[1] else geometry.CIRCULAR
    laws = list(obj.Laws)
    law = geometry.Law.parse(laws[0], section) if laws and laws[0] else None
    if law is not None:
        return law
    radius = obj.Radii[0] if obj.Radii else 1.0
    end = obj.EndRadii[0] if obj.EndRadii else radius
    if section == geometry.G2 or abs(end - radius) > 1e-12:
        return geometry.Law([(0.0, radius), (1.0, end)], section)
    return radius


def is_faces(obj):
    return getattr(obj, "Kind", KINDS[0]) == KINDS[2]


def write_chamfers(obj, shape, chamfers, edges, angles=None):
    """Store chamfers on ``obj``: each distance, the other face's distance (or
    its angle), and a point on the face the first one is on."""
    angles = list(angles or [0.0] * len(chamfers))
    obj.Radii = [c.distance for c in chamfers]
    obj.EndRadii = [c.law.at(1.0) if c.law else c.distance for c in chamfers]
    obj.OtherDistances = [c.other for c in chamfers]
    obj.Angles = angles
    # A taper is its end distance; anything more is written out as a law.
    obj.Laws = [c.law.format() if c.law and len(c.law.points) > 2 else ""
                for c in chamfers]
    points = []
    for chamfer, edge in zip(chamfers, edges, strict=True):
        point = chamfer.first
        if point is None and edge is not None:
            point = geometry.first_point(shape, edge)
        points.append(point if point is not None else _origin())
    obj.FirstFaces = points


def is_chamfer(obj):
    return getattr(obj, "Kind", KINDS[0]) == KINDS[1]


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
        if "Kind" not in obj.PropertiesList:
            obj.addProperty("App::PropertyEnumeration", "Kind", "Blend",
                            "A fillet (rounded), a chamfer (cut flat), or a fillet "
                            "between two faces that share no edge (Edges holds the faces)")
            obj.Kind = KINDS
            obj.Kind = KINDS[0]
        elif list(obj.getEnumerationsOfProperty("Kind")) != KINDS:
            kind = obj.Kind  # saved before a kind was added
            obj.Kind = KINDS
            obj.Kind = kind
        add("App::PropertyFloatList", "OtherDistances",
            "Chamfer: the distance along each edge's other face; Radii is along "
            "the face FirstFaces marks")
        add("App::PropertyFloatList", "Angles",
            "Chamfer: degrees from the first face, in place of OtherDistances; "
            "0 uses OtherDistances")
        add("App::PropertyVectorList", "FirstFaces",
            "Chamfer: a point on the face each edge's first distance runs along", 2)
        add("App::PropertyString", "Strategy",
            "Strategy that built the last result; tried first next time", 1)
        add("App::PropertyString", "Diagnostics", "What happened on the last recompute", 1)
        add("App::PropertyVectorList", "Fingerprints",
            "Points along each edge, to find it again if an upstream change splits it", 2)
        if "Accept" not in obj.PropertiesList:
            obj.addProperty("App::PropertyString", "Accept", "Bridge",
                            "An approximate bridge the person accepted in the panel "
                            "(full-round, sliver, partial), rebuilt on every recompute; "
                            "empty builds the blend as asked")
        if "BridgeShape" not in obj.PropertiesList:
            obj.addProperty("Part::PropertyPartShape", "BridgeShape", "Bridge",
                            "What the last bridge added or removed, for a preview")
            obj.setEditorMode("BridgeShape", 2)
        if "BridgeNote" not in obj.PropertiesList:
            obj.addProperty("App::PropertyString", "BridgeNote", "Bridge",
                            "How the last result was bridged, if it was")
            obj.setEditorMode("BridgeNote", 1)

    def onDocumentRestored(self, obj):
        self._ensure_properties(obj)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def execute(self, obj):
        from freecad.blend import bridge, strategies

        if is_faces(obj):
            self._faces(obj)
            return
        base, names = _link(obj)
        shape = base.Shape
        edges, notes, recovered = resolve(shape, names, obj.Fingerprints)
        specs = _specs(obj, edges, shape)

        if getattr(obj, "Accept", ""):
            self._accepted(obj, shape, specs, names, edges, recovered, notes)
            return

        result, attempts = strategies.solve(shape, specs, strategies=_order(obj.Strategy))
        if result is None:
            obj.Diagnostics = "\n".join(notes + [strategies.explain(attempts)])
            raise RuntimeError(strategies.explain(attempts))

        winner = attempts[-1]
        warnings = winner.verdict.metrics.get("warnings", [])
        obj.Shape = result
        obj.Strategy = winner.name
        obj.Fingerprints = _fingerprints(obj.Fingerprints, names, edges, recovered)
        strategy = getattr(bridge, winner.name, None)
        if strategy is not None and strategies.is_bridge(strategy):
            obj.BridgeShape = bridge.bridge_shape(result, shape)
            obj.BridgeNote = "%s: %s" % (strategy.recipe, strategy.label)
        else:
            obj.BridgeShape = _empty()
            obj.BridgeNote = ""
        obj.Diagnostics = "\n".join(
            notes + [w["reason"] for w in warnings]
            + ([obj.BridgeNote[0].upper() + obj.BridgeNote[1:] + "."] if obj.BridgeNote else [])
            + ["Built with '%s' after %d attempt(s)." % (winner.name, len(attempts))])

    @staticmethod
    def _faces(obj):
        from freecad.blend import face_blend

        base, names = _link(obj)
        shape = base.Shape
        faces = []
        for name in names:
            face = _face_by_name(shape, name)
            if face is None:
                reason = ("%s is gone: an upstream change removed it. Pick the two faces "
                          "again." % _plain(name))
                obj.Diagnostics = reason
                raise RuntimeError(reason)
            faces.append(face)
        result, message = face_blend.solve(shape, faces, face_size(obj))
        if result is None:
            obj.Diagnostics = message
            raise RuntimeError(message)
        obj.Shape = result
        obj.Strategy = "face_to_face"
        obj.BridgeShape = _empty()
        obj.BridgeNote = ""
        obj.Diagnostics = message

    @staticmethod
    def _accepted(obj, shape, specs, names, edges, recovered, notes):
        from freecad.blend import bridge

        suggestion = bridge.accepted(shape, specs, obj.Accept)
        if suggestion is None:
            reason = ("The accepted bridge (%s) no longer builds a valid result on this "
                      "part. Clear Accept to blend as asked." % obj.Accept)
            obj.Diagnostics = "\n".join(notes + [reason])
            raise RuntimeError(reason)
        obj.Shape = suggestion.shape
        obj.Strategy = ""
        obj.Fingerprints = _fingerprints(obj.Fingerprints, names, edges, recovered)
        obj.BridgeShape = bridge.bridge_shape(suggestion.shape, shape)
        obj.BridgeNote = "%s (accepted): %s" % (suggestion.recipe, suggestion.text)
        obj.Diagnostics = "\n".join(notes + [obj.BridgeNote])


def _empty():
    import Part

    return Part.Shape()


def _link(obj):
    if not obj.Edges:
        raise RuntimeError("no edges to blend")
    base, names = obj.Edges
    if base is None:
        raise RuntimeError("the base object is missing")
    return base, list(names)


def _specs(obj, edges, shape=None):
    if is_chamfer(obj):
        return _chamfer_specs(obj, edges, shape)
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


def _chamfer_specs(obj, edges, shape):
    """Chamfer specs from the properties: Radii (and EndRadii, or Laws) the
    first distance along each edge, OtherDistances or Angles the other."""
    distances = list(obj.Radii)
    ends = list(obj.EndRadii) or distances
    laws = list(getattr(obj, "Laws", []))
    others = list(getattr(obj, "OtherDistances", [])) or distances
    angles = list(getattr(obj, "Angles", []))
    firsts = list(getattr(obj, "FirstFaces", []))
    specs = []
    for (index, edge) in edges:
        d = distances[index] if index < len(distances) else distances[-1]
        other = others[index] if index < len(others) else d
        angle = angles[index] if index < len(angles) else 0.0
        if angle and shape is not None:
            other = geometry.by_angle(shape, edge, d, angle)
        first = firsts[index] if index < len(firsts) and firsts[index].Length > 0 else None
        end = ends[index] if index < len(ends) else d
        law = geometry.Law.parse(laws[index]) if index < len(laws) else None
        if law is None and abs(end - d) > 1e-12:
            law = geometry.Law([(0.0, d), (1.0, end)])
        specs.append((edge, geometry.Chamfer(d, other, first, law)))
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


def _face_by_name(shape, name):
    if name.startswith("?") or not name.startswith("Face"):
        return None
    try:
        number = int(name[4:])
    except ValueError:
        return None
    if 1 <= number <= len(shape.Faces):
        return shape.Faces[number - 1]
    return None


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

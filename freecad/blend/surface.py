"""Surface-built blends: what OCCT's fillet cannot express.

``BRepFilletAPI_MakeFillet`` reaches Python with a constant radius or a linear
taper, and a circular cross-section only. Here a blend is built from its
cross-sections instead. Each is a closed profile in the plane across the edge:
the edge's point, the two points where the blend meets its faces, and the
blend's curve between them. Lofted along the edge, the profiles make the
*corner wedge*: the material a convex blend removes, or the material a concave
blend adds. One boolean then applies it.

That opens two things OCCT's fillet cannot do:

* **Any radius law**: the profile at each station takes its own radius
  (``geometry.Law``), through as many points as wanted.
* **A G2 cross-section**: a quintic Bezier whose first three control points lie
  on one face and last three on the other, so it meets each face with zero
  curvature, exactly as a plane has - curvature-continuous, where a circular
  fillet is only tangent.

With a circular section and a constant radius this reproduces OCCT's fillet to
the fourth decimal of volume on the cases measured, convex and concave.

Scope, for now: straight edges between two planar faces. Where blended edges
meet, every edge at that corner must be blended, all convex or all concave:
``corner`` patches it. Anything else
is "not applicable", and the solver moves on. The result goes through the same
validator as every other strategy.
"""
import math

from freecad.blend import geometry

#: A varying radius is lofted through 2 * STATIONS + 1 cross-sections.
STATIONS = 9

#: Where the G2 section's inner control points sit, as a fraction of the way
#: from each tangent point to the edge.
G2_PULL = 0.55

#: The G2 section starts this much further from the edge than a circular one of
#: the same radius, so it removes about as much material.
G2_SETBACK = 1.25


class NotApplicable(Exception):
    """This request is outside what surface-built blends handle yet."""


def applicable(shape, specs):
    """Why ``specs`` cannot be surface-built, or ``None`` if they can."""
    for i, spec in enumerate(specs):
        edge = spec[0]
        if edge.Curve.TypeId != "Part::GeomLine":
            return "edge %d is not straight" % (i + 1)
        faces = geometry.adjacent_faces(shape, edge)
        if len(faces) != 2 or any(f.Surface.TypeId != "Part::GeomPlane" for f in faces):
            return "edge %d is not between two flat faces" % (i + 1)
    if any(geometry.shares_vertex(a[0], b[0])
           for i, a in enumerate(specs) for b in specs[i + 1:]):
        from freecad.blend import corner

        try:
            corner.plan(shape, specs, _profile)
        except corner.NotPatchable as exc:
            return "blended edges meet where a corner patch cannot go: %s" % exc
    return None


def surface_built(shape, specs):
    """The solver strategy: build every spec from its cross-sections.

    Out of scope is quiet (``None``) for an ordinary fillet, which OCCT has
    already tried, but loud for a radius law or G2 section, where this is the
    only builder and the person needs to know why it cannot.
    """
    reason = applicable(shape, specs)
    if reason is not None:
        if any(geometry.is_law(spec) for spec in specs):
            raise NotApplicable("surface-built blends need " + _scope(reason))
        return None
    from freecad.blend import corner

    corners = corner.plan(shape, specs, _profile)
    if corners:
        wedges = [wedge(shape, spec[0], _law(spec), span=corner.span(specs, corners, i))
                  for i, spec in enumerate(specs)]
        return corner.build(shape, specs, wedges, corners).removeSplitter()
    result = shape
    for spec in specs:
        edges = geometry.locate(result, spec[0]) if result is not shape else [spec[0]]
        if len(edges) != 1:
            raise RuntimeError("an earlier blend changed an edge this one needed")
        result = blend_edge(result, edges[0], _law(spec))
    return result


#: The solver reads this to offer the strategy radius laws and G2 sections.
surface_built.builds_laws = True


def _scope(reason):
    return ("straight edges between flat faces, meeting only at corners where "
            "every edge is blended (%s)" % reason)


def _law(spec):
    if geometry.is_law(spec):
        return spec[1]
    r1, r2 = geometry.radii(spec)
    return geometry.Law([(0.0, r1), (1.0, r2)])


def blend_edge(shape, edge, law, profile=None):
    """Blend one straight edge between two planar faces, following ``law``.

    ``profile(point, normals, radius, convex, section)`` builds each closed
    cross-section; the default is the rolling ball's (or G2) profile. The
    bridges pass their own: a cliff profile, ending on a face's far edge.
    """
    built = wedge(shape, edge, law, profile)
    name_from_edge(built.solid, shape, edge)
    result = shape.cut(built.solid) if built.convex else shape.fuse(built.solid)
    return result.removeSplitter()


class Wedge:
    """The material a blend removes (convex) or adds (concave) along one edge.

    ``ends`` are its first and last cross-sections (closed wires), at
    ``span``'s two fractions of the edge from its first vertex.
    """

    def __init__(self, solid, convex, ends, span):
        self.solid = solid
        self.convex = convex
        self.ends = ends
        self.span = span


def wedge(shape, edge, law, profile=None, span=(0.0, 1.0)):
    """The corner wedge over ``span`` of ``edge`` (fractions from its first
    vertex): the whole edge, or less of it where a corner patch takes over."""
    profile = profile or _profile
    faces = geometry.adjacent_faces(shape, edge)
    start, end = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
    middle = (start + end) * 0.5
    normals = [_normal(face, middle) for face in faces]
    convex = _is_convex(shape, middle, normals)

    constant = all(abs(r - law.points[0][1]) < 1e-12 for _, r in law.points)
    # Constant: two profiles make the exact, ruled wedge. Varying: enough
    # stations for the loft to follow the law.
    count = 2 if constant else 2 * STATIONS + 1
    first, last = span
    profiles = []
    for i in range(count):
        t = first + (last - first) * i / (count - 1)
        point = start + (end - start) * t
        profiles.append(profile(point, normals, law.at(t), convex, law.section))

    import Part

    solid = Part.makeLoft(profiles, True, count == 2)
    if not solid.isValid() or solid.Volume <= 0:
        raise RuntimeError("the blend's wedge did not form a solid")
    return Wedge(solid, convex, (profiles[0], profiles[-1]), span)


#: Op code in the element names of surface-built blend faces, as FLT is for
#: OCCT's fillets: "Edge10;:G;BRG..." reads "generated from Edge10 by a blend".
OP = "BRG"


def name_from_edge(wedge, shape, edge):
    """Name the wedge's blend face after the base edge it rounds.

    Without this the face's name in the result comes from the wedge's own face
    numbers, which depend on how the loft happened to be built: change the law
    and the name could move. Declared as *generated from the edge*, it reads
    like OCCT's own fillet faces and stays put.

    The blend face is the one face of the wedge that does not touch the edge:
    the strips lie along it and the end caps meet it at its ends. (Not "the
    non-planar one": a smooth loft makes the flat strips B-splines too.)
    """
    if not getattr(shape, "Tag", 0) or not shape.ElementMapSize:
        return False  # an unnamed shape has nothing to name from
    blend = [f for f in wedge.Faces if f.distToShape(edge)[0] > 1e-6]
    if len(blend) != 1:
        return False
    index = next(i for i, e in enumerate(shape.Edges, start=1) if e.isSame(edge))
    source = shape.getElement("Edge%d" % index)
    if not source.ElementMapSize:
        return False  # FreeCAD 1.1: sub-shapes come without their names
    wedge.Tag = shape.Tag
    wedge.mapShapes([(source, blend[0])], [], OP)
    return True


def _normal(face, point):
    u, v = face.Surface.parameter(point)
    return face.normalAt(u, v)


def _is_convex(shape, point, normals):
    """Convex when a step out of one face and back past the other leaves the part.

    Along the bisector both kinds of corner look alike (material behind,
    nothing in front); off it they differ.
    """
    probe = point - normals[0] * 1e-3 + normals[1] * 1e-3
    return not shape.isInside(probe, 1e-7, True)


def _profile(point, normals, radius, convex, section):
    import Part

    n1, n2 = normals
    bisector = n1 + n2
    bisector.normalize()
    wedge = math.pi - n1.getAngle(n2)
    if wedge <= 1e-6 or wedge >= math.pi - 1e-6:
        raise RuntimeError("the faces meet flat or folded back; there is no corner to blend")
    reach = radius / math.sin(wedge / 2.0)
    side = -1.0 if convex else 1.0
    centre = point + bisector * (side * reach)
    t1 = centre - n1 * (side * radius)
    t2 = centre - n2 * (side * radius)

    if section == geometry.G2:
        t1 = point + (t1 - point) * G2_SETBACK
        t2 = point + (t2 - point) * G2_SETBACK
        poles = [t2, t2 + (point - t2) * (G2_PULL / 2), t2 + (point - t2) * G2_PULL,
                 t1 + (point - t1) * G2_PULL, t1 + (point - t1) * (G2_PULL / 2), t1]
        curve = Part.BezierCurve()
        curve.setPoles(poles)
        bend = curve.toShape()
    else:
        middle = centre - bisector * (side * radius)
        bend = Part.Arc(t2, middle, t1).toShape()
    return Part.Wire([Part.LineSegment(t1, point).toShape(),
                      Part.LineSegment(point, t2).toShape(), bend])

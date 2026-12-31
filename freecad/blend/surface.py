# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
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

Straight edges between two planar faces are lofted, which is exact. Any other
edge that lies in a plane, between faces that run straight across it (a
cylinder's or cone's rim, an extruded outline's top edge), is *swept*: the
profiles ride the edge in a frame whose binormal is the edge's plane normal
(``BRepOffsetAPI_MakePipeShell``), so the wedge's strips stay on the faces'
own surfaces (to 1e-6, the sweep's tolerance) and the cut finds them. A
constant circular blend swept this way matches OCCT's fillet volume to the
fourth decimal on a cylinder's rims, a boss's root and a frustum. A closed
edge is swept in two open halves: a closed spine with several sections does
not build on a B-spline.

A curved edge's blend is not cut in but *sewn* in: the two faces are split
along the blend's tangent lines, the strips between those lines and the edge
are dropped, and the blend faces take their place (``_resurface``). A cut has
to intersect each face with a blend face that meets it tangentially all
along, and on a B-spline with a varying circular law that came back in
kinked (C0) pieces or missed, leaving the wedge behind as a second solid
(measured, 26.3: 3 of 15 round outlines built, 15 of 21 open edges). Sewn,
all of them did, laws and G2 alike. An open edge is swept on past its ends
and trimmed at its end walls, so the blend ends where the wall is
(``_resurface_open``): flat or curved, one or two walls at an end, each
trimmed at its own surface. A straight edge whose walls lean or curve goes
the same way, where a cut ending square to the edge left a sliver.

Where blended edges meet, every edge at that corner must be blended, all
convex or all concave: ``corner`` patches it, curved edges included. A
straight edge with a cylinder running along it (a D's seam, a round notch's)
has the rolling ball's exact section (``rolled``), the ball touching the
circle: the same at every station, so constant and round only. Anything
else is "not applicable", and the solver moves on. The result goes through
the same validator as every other strategy.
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


#: How far a face may lie off the straight line across the edge, over the
#: blend's width, for a swept blend to sit on it (mm). A cylinder's or cone's
#: rim is straight across to rounding; a sphere or a cylinder along its length
#: is not.
STRAIGHT_ACROSS = 1e-7

#: The sweep's 3D and boundary tolerance (mm). At 1e-4, its default, the
#: strips stray 1e-5 off a cylinder and the cut misses them (measured).
SWEEP_TOLERANCE = 1e-6

#: Where a swept edge is checked for faces running straight across it.
CHECKS = (0.0, 0.25, 0.5, 0.75, 1.0)


class NotApplicable(Exception):
    """This request is outside what surface-built blends handle yet."""


def is_flat(shape, edge):
    """A straight edge between two planar faces: lofted, the exact case."""
    faces = geometry.adjacent_faces(shape, edge)
    return (edge.Curve.TypeId == "Part::GeomLine" and len(faces) == 2
            and all(f.Surface.TypeId == "Part::GeomPlane" for f in faces))


def along(shape, edge):
    """A straight edge with a cylinder running along it on one side or both
    (its axis the edge's way), planes otherwise: every cross-section is the
    same, so a constant round blend there is exact (``rolled``)."""
    if edge.Curve.TypeId != "Part::GeomLine":
        return False
    faces = geometry.adjacent_faces(shape, edge)
    if len(faces) != 2:
        return False
    d = edge.Curve.Direction
    kinds = []
    for f in faces:
        s = f.Surface
        if s.TypeId == "Part::GeomPlane":
            kinds.append("plane")
        elif s.TypeId == "Part::GeomCylinder" and abs(abs(s.Axis.dot(d)) - 1) < 1e-9:
            kinds.append("cylinder")
        else:
            return False
    return "cylinder" in kinds


def applicable(shape, specs, curved=True):
    """Why ``specs`` cannot be surface-built, or ``None`` if they can.

    ``curved=False`` keeps to straight edges between flat faces, for the
    bridges, whose profiles assume a face's normal does not turn.
    """
    for i, spec in enumerate(specs):
        reason = _edge_scope(shape, spec, curved)
        if reason is not None:
            return "edge %d %s" % (i + 1, reason)
    meeting = [(a, b) for i, a in enumerate(specs) for b in specs[i + 1:]
               if geometry.shares_vertex(a[0], b[0]) and not smooth_join(a[0], b[0])]
    for i, a in enumerate(specs):
        for b in specs[i + 1:]:
            if smooth_join(a[0], b[0]):
                point = _join(a[0], b[0])
                if abs(_size_at(a, point) - _size_at(b, point)) > 1e-6 or \
                        _law(a).section != _law(b).section:
                    return ("edges running on into each other are asked for at "
                            "different sizes (or sections) where they meet")
    if meeting and any(geometry.is_chamfer(s) for s in specs):
        return _chamfer_corners(shape, meeting)
    if meeting:
        from freecad.blend import corner

        try:
            corner.plan(shape, specs, _profile)
        except corner.NotPatchable as exc:
            return "blended edges meet where a corner patch cannot go: %s" % exc
    return None


def _chamfer_corners(shape, meeting):
    """Why chamfers meeting at corners cannot be cut together, or ``None``.

    A chamfer is flat across, so where convex ones meet, the union of their
    wedges, each running the whole edge and on to the walls at its ends, cuts
    the mitre exactly: no patch; where concave ones meet, the union of theirs
    fills the inside mitre. Where the outline turns inward (an L's top, a
    square boss's foot) the mitre lies past both edges' ends (``_turn_in``).
    An outside chamfer meeting an inside one is a ``MixedCorner`` or refused:
    what one cuts the other fills.
    """
    specs = list({id(s): s for pair in meeting for s in pair}.values())
    for a, b in meeting:
        point = _join(a[0], b[0])
        for spec in (a, b):
            if not is_flat(shape, spec[0]) and _end_at(shape, spec[0], point) is None:
                return "chamfers meet at a corner where a curved edge has no wall to end on"
        convex = [_convexity(shape, s[0], geometry.adjacent_faces(shape, s[0]))
                  for s in (a, b)]
        if convex[0] != convex[1]:
            corner = mixed_corner(shape, specs, point)
            if isinstance(corner, str):
                return corner
        elif _turns_in(shape, a[0], b[0], point, convex[0]) and \
                not isinstance(mixed_corner(shape, specs, point), MixedCorner):
            for spec in (a, b):
                reason = _cannot_overrun(shape, spec[0])
                if reason is not None:
                    return reason
    return None


def _turns_in(shape, a, b, point, convex):
    """Does the outline turn inward from ``a`` to ``b``, both convex or both
    concave? At an L's top, ``b`` leaves on the open side of ``a``'s wall; at
    a square boss's foot, on the solid side of it."""
    faces_a, faces_b = (geometry.adjacent_faces(shape, e) for e in (a, b))
    wall = [f for f in faces_a if not any(f.isSame(g) for g in faces_b)]
    if len(wall) != 1:
        return False  # no face in common
    first, _last = _oriented(b)
    u = first if (b.valueAt(first) - point).Length < 1e-7 else _last
    away = b.tangentAt(u)
    if (b.valueAt(0.5 * (b.FirstParameter + b.LastParameter)) - point).dot(away) < 0:
        away = away * -1.0
    lean = away.dot(_normal(wall[0], point))
    return lean > 1e-7 if convex else lean < -1e-7


def _cannot_overrun(shape, edge):
    """Why a chamfer cannot be carried on past ``edge``'s end, or ``None``:
    a straight edge between flats, or an arc between faces turned about its
    axis, runs on as itself."""
    if is_flat(shape, edge):
        return None
    if edge.Curve.TypeId == "Part::GeomCircle":
        centre, axis = edge.Curve.Center, edge.Curve.Axis
        if all(_turned_about(f.Surface, centre, axis)
               for f in geometry.adjacent_faces(shape, edge)):
            return None
    return ("chamfers meet where the outline turns inward, at an edge that is neither "
            "straight nor an arc")


def _turned_about(surface, centre, axis):
    if surface.TypeId not in ("Part::GeomPlane", "Part::GeomCylinder", "Part::GeomCone"):
        return False
    if abs(abs(surface.Axis.dot(axis)) - 1.0) > 1e-9:
        return False
    return surface.TypeId == "Part::GeomPlane" or \
        (surface.Center - centre).cross(axis).Length < 1e-7


def _turn_in(shape, a, b):
    """What two chamfers' wedges leave out where the outline turns inward:
    past the ends of both edges, all that lies under both chamfers run on
    (each cut alone would go too far, into the other's side)."""
    point = _join(a[0], b[0])
    size = max(geometry.largest(a), geometry.largest(b))
    ways = []
    for spec in (a, b):
        first, last = _oriented(spec[0])
        near = first if (spec[0].valueAt(first) - point).Length < 1e-7 else last
        ways.append(spec[0].tangentAt(near))
    # The two far lines cross within (d1 + d2) / sin of the corner.
    past = 3.0 * size / max(ways[0].cross(ways[1]).Length, 0.05)
    both = _overrun(shape, a, point, past).common(_overrun(shape, b, point, past))
    if len(both.Solids) != 1:
        raise RuntimeError("the chamfers could not be carried on to where they meet")
    return both.Solids[0]


def _end_at(shape, edge, point):
    """The ``_End`` of ``edge`` at ``point``, or ``None``."""
    first, last = _oriented(edge)
    if (edge.valueAt(first) - point).Length < 1e-7:
        return _end(shape, edge, first, -1.0)
    return _end(shape, edge, last, 1.0)


def _run_outs(shape, spec):
    """What a curved edge's wedge, square at its ends, leaves standing before
    a wall leaning away from it: its section there carried on, round the arc
    or straight along another curve's tangent, and trimmed at the wall. (A
    straight edge's wedge reaches its walls itself.)"""
    import Part

    edge = spec[0]
    if edge.isClosed() or is_flat(shape, edge) or along(shape, edge):
        return []
    faces = geometry.adjacent_faces(shape, edge)
    solids = []
    for vertex in edge.Vertexes:
        point = vertex.Point
        end = _end_at(shape, edge, point)
        if end is None or end.square:
            continue  # it runs on into the next edge, or ends on its wall
        section = profile_for(shape, spec)(
            point, [_normal(f, point) for f in faces], _size_at(spec, point),
            _convexity(shape, edge, faces), _law(spec).section)
        width = max((v.Point - point).Length for v in section.Vertexes)
        reach = REACH[0] * width / end.facing
        face = Part.Face(section)
        if _cannot_overrun(shape, edge) is None:
            circle = edge.Curve
            axis = circle.Axis
            if axis.cross(point - circle.Center).dot(end.tangent) < 0:
                axis = axis * -1.0
            run = face.revolve(circle.Center, axis,
                               min(math.degrees(reach / circle.Radius), 80.0))
        else:
            run = face.extrude(end.tangent * reach)
        size = 10.0 * (reach + width) + edge.Length
        beyond = end.beyond(size, section.discretize(24), end.tangent * reach)
        if len(end.walls) == 1:
            # What lies before the wall, not what is left of past it: round a
            # curved wall the run comes out beside the piece past it.
            wall = end.walls[0]
            before = beyond[0].copy()
            before.translate((wall.normal if wall.flat else end.tangent) * -size)
            kept = run.common(before)
        else:
            kept = run.cut(beyond)
        solids += [x for x in kept.Solids if x.Volume > 1e-9]
    return solids


def _overrun(shape, spec, point, past):
    """``spec``'s wedge at the size it has at ``point``, carried ``past`` the
    corner both ways: along the line, or round the arc."""
    import Part

    edge = spec[0]
    faces = geometry.adjacent_faces(shape, edge)
    section = profile_for(shape, spec)(
        point, [_normal(f, point) for f in faces], _size_at(spec, point),
        _convexity(shape, edge, faces), _law(spec).section)
    face = Part.Face(section)
    if edge.Curve.TypeId == "Part::GeomLine":
        way = edge.Curve.Direction * past
        face.translate(way * -1.0)
        return face.extrude(way * 2.0)
    circle = edge.Curve
    turn = min(math.degrees(past / circle.Radius), 80.0)
    face.rotate(circle.Center, circle.Axis, -turn)
    return face.revolve(circle.Center, circle.Axis, 2.0 * turn)


class MixedCorner:
    """Where an inside chamfer, one distance ``d`` on both its faces, ends at
    a square end, and the end face's two edges along its faces are chamfered
    outside alike: ``e`` on the end face, ``w`` on the inside chamfer's face.
    The corner stock FreeCAD makes, one flat face: from the outside chamfers'
    lines on the end face, ``d`` out from the corner, to the inside chamfer's
    cross-section ``w`` along its edge. So the outside chamfers start ``d``
    from the corner, and the tetrahedron ``cut`` beyond that face is taken
    away (measured: the same solid as stock's, face for face). Two distances
    on the inside chamfer, or outside ones unlike, and stock's corner face
    is twisted."""

    def __init__(self, point, inside, outside, cut, distance):
        self.point = point
        self.inside = inside        # the inside chamfer's spec
        self.outside = outside      # the two outside ones'
        self.cut = cut
        self.distance = distance    # the inside chamfer's, where the outside ones start


def mixed_corner(shape, specs, point):
    """The ``MixedCorner`` at ``point``, or why it is not one (a string)."""
    import Part

    at = [s for s in specs if any((v.Point - point).Length < 1e-7 for v in s[0].Vertexes)]
    convex = [_convexity(shape, s[0], geometry.adjacent_faces(shape, s[0])) for s in at]
    inside = [s for s, c in zip(at, convex, strict=True) if not c]
    outside = [s for s, c in zip(at, convex, strict=True) if c]
    if len(inside) != 1 or len(outside) != 2:
        return ("an outside chamfer meets an inside one at a corner other than an inside "
                "chamfer's square end with both its end face's edges chamfered")
    if any(spec[1].law is not None for spec in at):
        return "an outside chamfer meets an inside one at a corner, and one of them varies"
    if abs(inside[0][1].ratio - 1.0) > 1e-9:
        return ("an outside chamfer meets an inside one at a corner, and the inside one "
                "has two distances")
    if not all(is_flat(shape, spec[0]) for spec in at):
        return ("an outside chamfer meets an inside one at a corner where an edge is not "
                "straight between flat faces")
    d = inside[0][1].distance
    faces = geometry.adjacent_faces(shape, inside[0][0])
    pairs = []  # each outside chamfer's (on the end face, on the inside's face)
    for spec in outside:
        own = geometry.adjacent_faces(shape, spec[0])
        on = [any(f.isSame(g) for g in faces) for f in own]
        if len(own) != 2 or sum(on) != 1:
            return ("an outside chamfer meets an inside one at a corner, not along the "
                    "inside chamfer's faces")
        d1, d2 = geometry.chamfer_faces(shape, spec[0], spec[1])
        pairs.append((d1, d2) if on[1] else (d2, d1))
    (e, w), other = pairs
    if abs(e - other[0]) > 1e-9 or abs(w - other[1]) > 1e-9:
        return ("an outside chamfer meets an inside one at a corner, the two outside "
                "ones unlike")

    def away(edge):
        far = max(edge.Vertexes, key=lambda v: (v.Point - point).Length).Point
        return (far - point).normalize()

    x, u1, u2 = away(inside[0][0]), away(outside[0][0]), away(outside[1][0])
    if max(abs(x.dot(u1)), abs(x.dot(u2)), abs(u1.dot(u2))) > 1e-7:
        return "an outside chamfer meets an inside one at a corner that is not square"
    for spec in outside:
        if spec[0].Length < 2 * d:
            return "an outside chamfer meets an inside one at a corner, on too short an edge"
    # The corner face, -(e/w)s + a + b = d - e in (x, u1, u2), meets the
    # line a = b = d at s = w(d + e)/e.
    corners = [point + u1 * d - u2 * e, point - u1 * e + u2 * d, point + (u1 + u2) * d,
               point + x * (w * (d + e) / e) + (u1 + u2) * d]
    a, b, c, e = corners
    cut = Part.Solid(Part.Shell([Part.Face(Part.makePolygon([p, q, r, p]))
                                 for p, q, r in ((a, b, c), (a, b, e), (a, c, e), (b, c, e))]))
    return MixedCorner(point, inside[0], outside, cut, d)


def smooth_join(a, b):
    """Do ``a`` and ``b`` run on into each other, tangent where they meet?

    No corner to patch there: each blend ends square at the join, where the
    two cross-sections are one (both square to the one tangent), and the
    blends meet face to face, as OCCT's do along a tangent chain.
    """
    return geometry.shares_vertex(a, b) and geometry.tangent_at_shared_vertex(a, b)


def _join(a, b):
    """The point where ``a`` and ``b`` meet."""
    return next(va.Point for va in a.Vertexes for vb in b.Vertexes
                if (va.Point - vb.Point).Length < 1e-7)


def _size_at(spec, point):
    """The spec's radius at the end of its edge that is ``point``."""
    first, last = _oriented(spec[0])
    near_first = (spec[0].valueAt(first) - point).Length
    near_last = (spec[0].valueAt(last) - point).Length
    return _law(spec).at(0.0 if near_first <= near_last else 1.0)


def runs_on(shape, specs):
    """``specs`` and, for an edge running on into an edge not asked for
    without a corner, that edge too, at the size the blend has there, and so
    on round the run: as OCCT's fillet takes the whole tangent chain. There
    is no wall to end on where the edge only turns. Only onto an edge that
    turns the same way (a convex blend does not run on into a concave one),
    and in the spec's own form: a radius stays a radius, for OCCT."""
    out = list(specs)
    frontier = list(specs)
    while frontier:
        spec = frontier.pop()
        edge = spec[0]
        for vertex in edge.Vertexes:
            for other in _runs_into(shape, edge, vertex):
                if any(other.isSame(s[0]) for s in out):
                    continue
                if geometry.is_chamfer(spec):
                    # The same chamfer on, at its size there: its ``first``
                    # point still tells the faces apart, the run's faces
                    # being the same ones.
                    chamfer = spec[1]
                    if chamfer.law is not None:
                        size = _size_at(spec, vertex.Point)
                        chamfer = geometry.Chamfer(size, size * chamfer.ratio, chamfer.first)
                    out.append((other, chamfer))
                    frontier.append(out[-1])
                    continue
                size = _size_at(spec, vertex.Point)
                added = ((other, geometry.Law([(0.0, size)], spec[1].section))
                         if geometry.is_law(spec) else (other, size))
                out.append(added)
                frontier.append(added)
    return out


def _runs_into(shape, edge, vertex):
    """The edges ``edge`` runs on into at ``vertex``: tangent there, between
    two faces, and turning the same way (``runs_on``)."""
    candidates = [other for other in shape.ancestorsOfType(vertex, type(edge))
                  if not other.isSame(edge) and not geometry.is_degenerate(other)
                  and smooth_join(edge, other)
                  and len(geometry.adjacent_faces(shape, other)) == 2]
    faces = geometry.adjacent_faces(shape, edge)
    if not candidates or len(faces) != 2:
        return []
    try:
        turn = _convexity(shape, edge, faces)
    except RuntimeError:
        return []
    out = []
    for other in candidates:
        try:
            if _convexity(shape, other, geometry.adjacent_faces(shape, other)) == turn:
                out.append(other)
        except RuntimeError:
            continue
    return out


def _edge_scope(shape, spec, curved):
    edge = spec[0]
    faces = geometry.adjacent_faces(shape, edge)
    if len(faces) != 2:
        return "is not between two faces"
    if is_flat(shape, edge):
        return None
    if not curved:
        return ("is not straight" if edge.Curve.TypeId != "Part::GeomLine"
                else "is not between two flat faces")
    if along(shape, edge):
        law = _law(spec)
        if not _constant(law) or law.section != geometry.CIRCULAR or \
                geometry.is_chamfer(spec):
            return ("runs along a face that curves across it, where only a constant "
                    "round blend is built")
        return None
    if edge.Curve.TypeId == "Part::GeomLine":
        return "is straight, but not between two flat faces"
    if _plane_of(edge) is None:
        return "does not lie in a plane"
    law = _law(spec)
    profile = profile_for(shape, spec)
    if edge.isClosed() and edge.tangentAt(edge.FirstParameter).getAngle(
            edge.tangentAt(edge.LastParameter)) > geometry.TANGENT_ANGLE:
        return "meets itself at a corner"
    if edge.isClosed() and abs(law.at(0.0) - law.at(1.0)) > 1e-9:
        return ("goes all the way round, and its law ends at a different size "
                "from the one it starts at")
    try:
        convex = _convexity(shape, edge, faces)
        for t in CHECKS:
            point = point_at(edge, t)
            normals = [_normal(face, point) for face in faces]
            wire = profile(point, normals, law.largest, convex, law.section)
            if _stray(wire, point, faces) > STRAIGHT_ACROSS:
                return "runs between faces that curve across it"
    except RuntimeError as exc:
        return "has no corner to blend (%s)" % exc
    return None


def _plane_of(edge):
    try:
        plane = edge.findPlane()
    except Exception:  # noqa: BLE001 - OCCT finds no plane for some curves
        return None
    return plane


def _stray(wire, point, faces):
    """How far the profile's two straight sides leave the faces' surfaces."""
    worst = 0.0
    for side, face in zip(wire.Edges[:2], faces, strict=True):
        surface = face.Surface
        for k in range(1, 5):
            p = side.valueAt(side.FirstParameter
                             + (side.LastParameter - side.FirstParameter) * k / 4)
            u, v = surface.parameter(p)
            worst = max(worst, (surface.value(u, v) - p).Length)
    return worst


def point_at(edge, t):
    """The point ``t`` of the way along ``edge`` from its first vertex."""
    first, last = _oriented(edge)
    return edge.valueAt(first + (last - first) * t)


def surface_built(shape, specs):
    """The solver strategy: build every spec from its cross-sections.

    Out of scope is quiet (``None``) for an ordinary fillet, which OCCT has
    already tried, but loud for a radius law or G2 section, where this is the
    only builder and the person needs to know why it cannot.
    """
    if any(geometry.is_chamfer(spec) for spec in specs):
        # Nothing to cut where the faces meet flat, nor at a pole.
        specs = [spec for spec in specs if geometry.has_corner(shape, spec[0])
                 and not geometry.is_degenerate(spec[0])]
        if not specs:
            return None
    reason = applicable(shape, specs)
    if reason is not None:
        if any(geometry.is_law(spec) or _varies(spec) for spec in specs):
            raise NotApplicable("surface-built blends need " + _scope(reason))
        return None
    if any(_over_a_hole(shape, spec) for spec in specs):
        if any(_varies(spec) for spec in specs):
            raise NotApplicable("a concave chamfer over a hole's mouth would put a lid "
                                "on it; there is no bridge for chamfers yet")
        return None  # R1's: suppressed, blended, and the hole cut through it
    if any(geometry.is_chamfer(spec) for spec in specs):
        return _chamfers_built(shape, specs)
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


def _varies(spec):
    return geometry.is_chamfer(spec) and spec[1].law is not None


def _chamfers_built(shape, specs):
    """Chamfers from their cross-sections, a triangle each.

    Meeting at corners, every wedge is made on the part as it is and their
    union cut at once (``_chamfer_corners``). Apart, one after another, as
    fillets are: cut in, or sewn in on a curved edge, trimmed at leaning walls.
    """
    if any(not geometry.is_chamfer(spec) for spec in specs):
        raise NotApplicable("fillets and chamfers are not built together")
    for i, spec in enumerate(specs):
        reason = chamfer_overflow(shape, spec, specs)
        if reason is not None:
            if _varies(spec):
                raise NotApplicable("edge %d's chamfer %s" % (i + 1, reason))
            return None
    return build_chamfers(shape, specs)


def build_chamfers(shape, specs, together=False):
    """Cut ``specs``' chamfers, unchecked against the room on their faces:
    for a suggestion that takes a flat to a face's far edge on purpose.
    ``together``: every wedge on the part as it is, their union cut at once,
    as where chamfers meet (straight edges between flat faces)."""
    pairs = [(a, b) for i, a in enumerate(specs) for b in specs[i + 1:]
             if geometry.shares_vertex(a[0], b[0])]
    # Meeting at a corner, or running on into each other: cut one after
    # another, the next chamfer's faces would be the ones the last one cut.
    if pairs or together:
        # An outside chamfer's wedge is cut away, an inside one's filled in;
        # where they meet, at a ``MixedCorner``, the outside ones start short
        # of the corner and its tetrahedron is cut away after the filling.
        mixed = _mixed_corners(shape, specs, pairs)
        cut, fill = [m.cut for m in mixed], []
        for spec in specs:
            built = wedge(shape, spec[0], _law(spec), profile_for(shape, spec),
                          span=_short_of(spec, mixed))
            name_from_edge(built.solid, shape, spec[0])
            (cut if built.convex else fill).append(built.solid)
            (cut if built.convex else fill).extend(_run_outs(shape, spec))
        for a, b in pairs:
            if smooth_join(a[0], b[0]):
                continue
            point = _join(a[0], b[0])
            convex = [_convexity(shape, s[0], geometry.adjacent_faces(shape, s[0]))
                      for s in (a, b)]
            if convex[0] == convex[1] and _turns_in(shape, a[0], b[0], point, convex[0]) \
                    and not any((m.point - point).Length < 1e-7 for m in mixed):
                (cut if convex[0] else fill).append(_turn_in(shape, a, b))
        result = shape
        if fill:
            result = result.fuse(fill[0] if len(fill) == 1 else fill[0].fuse(fill[1:]))
        if cut:
            result = result.cut(cut[0] if len(cut) == 1 else cut[0].fuse(cut[1:]))
        return result.copy().removeSplitter()
    result = shape
    for spec in specs:
        edges = geometry.locate(result, spec[0]) if result is not shape else [spec[0]]
        if len(edges) != 1:
            raise RuntimeError("an earlier chamfer changed an edge this one needed")
        moved = (edges[0], spec[1])
        result = blend_edge(result, edges[0], _law(moved), profile_for(result, moved))
    return result


def _mixed_corners(shape, specs, pairs):
    """The ``MixedCorner`` at each corner where an outside chamfer meets an
    inside one (``_chamfer_corners`` has refused the rest)."""
    found = []
    for a, b in pairs:
        if smooth_join(a[0], b[0]):
            continue
        point = _join(a[0], b[0])
        if any((m.point - point).Length < 1e-7 for m in found):
            continue
        faces_a = geometry.adjacent_faces(shape, a[0])
        faces_b = geometry.adjacent_faces(shape, b[0])
        if _convexity(shape, a[0], faces_a) != _convexity(shape, b[0], faces_b):
            corner = mixed_corner(shape, specs, point)
            if isinstance(corner, str):
                raise NotApplicable(corner)
            found.append(corner)
    return found


def _short_of(spec, mixed):
    """The span of ``spec``'s edge its wedge takes: an outside chamfer at a
    ``MixedCorner`` starts its distance short of the corner."""
    edge = spec[0]
    first, last = 0.0, 1.0
    for corner in mixed:
        if not any(spec is s for s in corner.outside):
            continue
        share = corner.distance / edge.Length
        if (edge.Vertexes[0].Point - corner.point).Length < 1e-7:
            first = share
        else:
            last = 1.0 - share
    return first, last


#: What a chamfer may not run into: off its face at a sharp edge, across a
#: sliver, or into another chamfer's (``diagnosis``'s D2, D5 and D3). A hole
#: or boss in the face (D4) it cuts through, as a cut would; a smooth edge
#: (D1) it runs on over.
OFF_THE_FACE = ("D2", "D5", "D3")


def chamfer_overflow(shape, spec, specs):
    """Why a chamfer does not fit as asked, or ``None``. Its distance on each
    face, at stations along the edge, against the room the diagnosis walks
    there; another chamfer coming the other way takes its share. Built
    regardless, the flat would run on past the face's end: a valid solid,
    and not the chamfer asked for (a flat right across is a suggestion's
    to offer). ``None`` too where the diagnosis cannot measure the edge."""
    from freecad.blend import diagnosis

    edge, chamfer = spec
    faces = geometry.adjacent_faces(shape, edge)
    if len(faces) != 2 or not diagnosis.measurable(shape, edge):
        return None
    shares = (1.0, chamfer.ratio)
    if geometry.first_index(shape, edge, chamfer) == 1:
        shares = (chamfer.ratio, 1.0)
    past = _past_the_centre(edge, faces, shares, spec)
    if past is not None:
        return past
    found = diagnosis.diagnose_edge(shape, (edge, geometry.largest(spec)),
                                    [(s[0], geometry.largest(s)) for s in specs])
    for side in found.sides:
        share = shares[0] if side.face.isSame(faces[0]) else shares[1]
        for i, t in enumerate(found.stations):
            width, kind, blocker = side.widths[i], side.kinds[i], side.blockers[i]
            if width is None or kind not in OFF_THE_FACE:
                continue
            need = _law(spec).at(t) * share
            room = width
            other = next((s for s in specs if blocker is not None
                          and s[0].isSame(blocker) and not s[0].isSame(edge)), None)
            if other is not None:  # it comes the other way: in proportion
                theirs = geometry.largest(other)
                room = width * need / (need + theirs) if need + theirs > 0 else width / 2
            if need > room - 1e-9:
                return ("%s: %.3f is asked where there is %.3f"
                        % (diagnosis.NAMES[kind], need, room))
    return None


def _past_the_centre(edge, faces, shares, spec):
    """On a circular edge, a chamfer across a face that runs in toward the
    circle's centre (a rounded corner's top, a boss's) cannot reach as far
    as the centre: its far line would shrink to nothing and come back the
    other way, as a fillet past its corner radius rolls over instead."""
    if edge.Curve.TypeId != "Part::GeomCircle":
        return None
    centre, radius = edge.Curve.Center, edge.Curve.Radius
    law = _law(spec)
    for face, share in zip(faces, shares, strict=True):
        point = point_at(edge, 0.5)
        try:
            normal = _normal(face, point)
        except Exception:  # noqa: BLE001 - off the surface: say nothing
            continue
        if abs(normal.getAngle(edge.Curve.Axis) % math.pi) > 1e-6 and \
                abs(normal.getAngle(edge.Curve.Axis) - math.pi) > 1e-6:
            continue  # not across the circle's plane
        toward = centre - point
        inside = face.isInside(point + toward * (1e-3 / max(toward.Length, 1e-12)), 1e-7, True)
        if not inside:
            continue
        need = law.largest * share
        if need > radius + 1e-7:
            return ("meets itself past the corner's centre: %.3f is asked where the "
                    "corner's radius is %.3f" % (need, radius))
    return None


def profile_for(shape, spec):
    """The cross-section maker for ``spec`` on ``shape``: the rolling ball's
    (or G2), or a chamfer's triangle with its distances on their faces."""
    if not geometry.is_chamfer(spec):
        return default_profile(shape, spec[0])
    chamfer = spec[1]
    shares = (1.0, chamfer.ratio)
    if geometry.first_index(shape, spec[0], chamfer) == 1:
        shares = (chamfer.ratio, 1.0)
    return chamfer_profile(shares)


def chamfer_profile(shares):
    """A chamfer's cross-section: from the edge's point along each face, its
    distance (``radius`` times that face's share) away, straight back across.
    The sides come first, face by face, as the rolling ball's do."""
    def profile(point, normals, radius, convex, section):
        import Part

        n1, n2 = normals
        bisector = n1 + n2
        bisector.normalize()
        wedge = math.pi - n1.getAngle(n2)
        if wedge <= 1e-6 or wedge >= math.pi - 1e-6:
            raise RuntimeError("the faces meet flat or folded back; there is no corner to cut")
        side = -1.0 if convex else 1.0
        centre = point + bisector * (side / math.sin(wedge / 2.0))
        points = []
        for normal, share in zip((n1, n2), shares, strict=True):
            along = centre - normal * side - point  # along the face, away from the edge
            along.normalize()
            points.append(point + along * (radius * share))
        t1, t2 = points
        return Part.Wire([Part.LineSegment(t1, point).toShape(),
                          Part.LineSegment(point, t2).toShape(),
                          Part.LineSegment(t2, t1).toShape()])
    return profile


def _over_a_hole(shape, spec):
    """Would this concave blend lie over a hole's mouth?

    A concave blend adds material: the wedge fills whatever it spans, a hole
    in the face by a wall's foot too, leaving a lid on it. Convex, it takes
    material away, as cutting the hole after it would, and a boss is kept;
    concave past a boss is a union either way. Only this case differs from
    blending before the feature.
    """
    from freecad.blend import diagnosis

    edge = spec[0]
    if geometry.is_chamfer(spec):
        # The diagnosis rolls a ball: one reaching as far along the faces.
        spec = (edge, geometry.largest(spec))
    faces = geometry.adjacent_faces(shape, edge)
    if len(faces) != 2:
        return False
    middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
    if _is_convex(shape, middle, [_normal(face, middle) for face in faces]):
        return False
    for item in diagnosis.diagnose(shape, [spec], failed=True):
        if item.kind != diagnosis.OBSTACLE or item.blocker is None or item.face is None:
            continue
        feature = diagnosis.feature_faces(shape, item.face, item.blocker)
        if not feature:
            continue
        rim = item.blocker.valueAt(item.blocker.FirstParameter)
        normal = _normal(item.face, rim)
        if all((face.CenterOfMass - rim).dot(normal) < 0 for face in feature):
            return True  # below the face: a hole, not a boss
    return False


def _scope(reason):
    return ("edges that lie in a plane, between faces running straight across "
            "them, meeting only at corners of straight edges where every edge is "
            "blended (%s)" % reason)


def _law(spec):
    if geometry.is_law(spec):
        return spec[1]
    if geometry.is_chamfer(spec):  # its first distance; the profile scales the other
        chamfer = spec[1]
        return chamfer.law if chamfer.law is not None else geometry.Law(
            [(0.0, chamfer.distance), (1.0, chamfer.distance)])
    r1, r2 = geometry.radii(spec)
    return geometry.Law([(0.0, r1), (1.0, r2)])


def blend_edge(shape, edge, law, profile=None):
    """Blend one edge, following ``law``.

    ``profile(point, normals, radius, convex, section)`` builds each closed
    cross-section; the default is the rolling ball's (or G2) profile. The
    bridges pass their own: a cliff profile, ending on a face's far edge.

    A straight edge between planes, square to its end walls, is cut in (or
    fused on). A curved one is sewn in: round, as it is (``_resurface``);
    open, swept on past its ends and trimmed at its end walls
    (``_resurface_open``). A straight edge whose walls lean or curve goes the
    same way. An end with no wall the sweep can reach (a dent of three or
    more on a convex edge, or a wall along the edge with no edge to run on
    into) is cut, square. An edge running on into another without a corner takes the run
    with it, as OCCT's fillet does (``runs_on``, from the solver).
    """
    flat = is_flat(shape, edge) or along(shape, edge)
    if not flat and edge.isClosed():
        built = wedge(shape, edge, law, profile)
        name_from_edge(built.solid, shape, edge)
        return _resurface(shape, edge, built)
    ends = _end_walls(shape, edge)
    # A straight edge with square ends cuts exactly: its wedge ends on the
    # walls. Any other end leaves a sliver standing (convex) or a lump or a
    # notch (concave), so it goes past the walls and is trimmed.
    if ends is not None and (not flat or not all(end.square for end in ends)):
        try:
            return _resurface_open(shape, edge, law, profile or default_profile(shape, edge),
                                   ends)
        except Unreachable:
            pass  # cut, square, as an end with no wall to reach is
    built = wedge(shape, edge, law, profile)
    name_from_edge(built.solid, shape, edge)
    if not built.convex:
        return shape.fuse(built.solid).copy().removeSplitter()  # on a copy: see _sew
    walls = _tangent_walls(shape, edge)
    solid = built.solid
    for face, point in walls:
        behind = _behind(face, point, solid, edge)
        if behind is not None:
            solid = solid.cut(behind)
    result = shape.cut(solid).copy().removeSplitter()
    if walls:
        _cover_tolerances(result)
    return result


def _tangent_walls(shape, edge):
    """The walls an end of ``edge`` meets running nearly along it (a boss its
    face is tangent to, taller than the edge), where the edge has no run to
    carry on into, as ``(face, point)`` pairs. Cut square, the wedge ran on into
    the boss and notched it: 0.28 mm3 at a 1 mm round (measured), which the
    validator passed. OCCT's own part is invalid there."""
    faces = geometry.adjacent_faces(shape, edge)
    out = []
    for vertex in edge.Vertexes:
        if _runs_into(shape, edge, vertex):
            continue
        point = vertex.Point
        tangent = edge.tangentAt(edge.Curve.parameter(point))
        for face in shape.ancestorsOfType(vertex, type(faces[0])):
            if any(face.isSame(f) for f in faces):
                continue
            if _Wall([face], point, tangent).facing < FACING:
                out.append((face, point))
    return out


def _behind(face, point, solid, edge):
    """What lies behind ``face``'s surface (in the material, by the face's
    outward normal), as deep as the wedge ``solid`` reaches from ``edge`` and
    over its span: the surface thickened. The whole surface, not the face: a
    boss's face starts where the part's other faces end (at the top of the
    block it stands on), and the notch was below that. ``None`` where the
    surface cannot be thickened so far (a boss narrower than the reach)."""
    import Part

    surface = face.Surface
    reach = 1.5 * max(edge.distToShape(Part.Vertex(x.Point))[0] for x in solid.Vertexes)
    bounds = surface.bounds()
    params = [surface.parameter(x.Point) for x in solid.Vertexes]
    span = []
    for k, periodic in ((0, surface.isUPeriodic()), (1, surface.isVPeriodic())):
        if periodic:
            span.append((bounds[2 * k], bounds[2 * k + 1]))
            continue
        found = [p[k] for p in params]
        span.append((max(min(found) - reach, bounds[2 * k]),
                     min(max(found) + reach, bounds[2 * k + 1])))
    u, v = surface.parameter(point)
    outward = 1.0 if face.normalAt(u, v).dot(surface.normal(u, v)) > 0 else -1.0
    patch = surface.toShape(span[0][0], span[0][1], span[1][0], span[1][1])
    for depth in (reach, reach / 2):
        try:
            behind = patch.makeOffsetShape(-outward * depth, 1e-7, fill=True)
        except Exception:  # noqa: BLE001 - OCCT's offset, not done
            continue
        if behind.isValid() and behind.Volume > 0:
            return behind
    return None


#: How near the faces beside the edge a blend face's edge must lie to be one
#: of its tangent lines (mm): ten times the sweep's tolerance. Its other
#: edges, the profiles where the two halves meet, stand off by a good part of
#: the radius.
ON_PART = 10 * SWEEP_TOLERANCE


def _resurface(shape, edge, built):
    """The part with a closed edge's corner replaced by the wedge's blend faces.

    Nothing is intersected face to face: the tangent lines already lie on the
    faces (to the sweep's tolerance), so splitting the faces along them is a
    1D split, and the blend faces are sewn into the gap the two strips leave.
    The faces keep their names through the split (``GFS``); the blend faces
    bring theirs from the wedge (``name_from_edge``).
    """
    blend = _blend_faces(built.solid, edge)
    if len(blend) != 2:
        raise RuntimeError("could not find the swept blend's faces")
    traces = _traces(shape, edge, blend)
    if len(traces) != 4:
        raise RuntimeError("the blend's tangent lines do not lie on the faces")
    return _sew(shape, edge, traces, blend, caps=[])


def _traces(shape, edge, blend):
    """The blend faces' tangent lines: their edges on the faces beside ``edge``."""
    import Part

    beside = Part.Compound(geometry.adjacent_faces(shape, edge))
    return [e for face in blend for e in face.Edges if e.Length > ON_PART
            and beside.distToShape(Part.Vertex(_middle(e)))[0] < ON_PART]


def _sew(shape, edge, traces, blend, caps):
    """Split the part along ``traces`` and the caps' edges, drop the strips
    between them and ``edge``, and sew ``blend`` into the gap.

    A cap is the blend's end on a wall. Where a face of the part lies under it
    (a convex blend ending on a box's end, a concave one at a boss), that
    piece of the face goes: the blend has taken it away, or covers it. Where
    none does (a concave blend's end in the air, a convex one cut into a
    boss), the cap is added: new wall, there.
    """
    import Part

    tools = traces + [e for cap in caps for e in cap.Edges]
    split = shape.generalFuse([Part.Compound(tools)], 0.0)[0]
    strips = [f for f in split.Faces
              if any(edge.distToShape(Part.Vertex(_middle(e)))[0] < 1e-7 for e in f.Edges)]
    if len(strips) != 2:
        raise RuntimeError("the blend runs off a face beside its edge")
    walls = Part.Compound([f for f in shape.Faces
                           if not any(f.isSame(g) for g in geometry.adjacent_faces(shape, edge))])
    covered = [c for c in caps if walls.distToShape(Part.Vertex(_inside(c)))[0] < 1e-7]
    added = [c for c in caps if not any(c.isSame(k) for k in covered)]
    corners = [f for f in split.Faces if not any(f.isSame(s) for s in strips)
               and any(c.distToShape(Part.Vertex(_inside(f)))[0] < 1e-7 for c in covered)]
    # A cap may lie across two faces of one wall (a wall a fuse left in two):
    # what goes must be the caps, all of them (to their curves' accuracy: a
    # G2 cap's area and its piece's part by 1e-5 of 0.31 mm2, measured).
    under, total = sum(f.Area for f in corners), sum(c.Area for c in covered)
    if abs(under - total) > 1e-3 * total:
        raise RuntimeError("the blend does not end cleanly on its end walls")
    gone = strips + corners
    shell = Part.Shell([f for f in split.Faces if not any(f.isSame(g) for g in gone)]
                       + blend + added)
    shell.sewShape()
    if shell.ShapeType != "Shell" or not shell.isClosed():
        raise RuntimeError("the blend faces did not close the part")
    solid = Part.Solid(shell)
    if solid.Volume < 0:
        solid.reverse()
    if caps:
        # An added cap and its wall are one face. Unified on a copy: merging
        # them reshaped the part's own wall face in place, and the next blend
        # of the part found a wall that was not there (measured).
        solid = solid.copy().removeSplitter()
    # The faces the split left alone are the part's own: widening their edges'
    # tolerances in place would change the part blended (and the next blend
    # of it, measured). A copy has its own.
    _cover_tolerances(solid)
    if not solid.isValid():
        # Where a G2 blend meets an end wall, BRepCheck has found the edge's
        # curves out of step though BOP's check passes; ShapeFix puts them
        # back (measured once in 21 open cases). The validator still judges.
        solid.fix(1e-7, 1e-7, 1e-4)
    return solid


def _inside(face):
    """A point inside ``face``: the middle of its mesh's largest triangle (its
    mesh's middle vertex can fall on the boundary), put back on its surface.

    Meshed on a copy: a face keeps its mesh, and one left by an earlier
    blend of the same part gave a different point (measured).
    """
    points, triangles = face.copy().tessellate(0.05)

    def area(t):
        return ((points[t[1]] - points[t[0]]).cross(points[t[2]] - points[t[0]])).Length

    t = max(triangles, key=area)
    middle = (points[t[0]] + points[t[1]] + points[t[2]]) * (1.0 / 3.0)
    u, v = face.Surface.parameter(middle)
    return face.Surface.value(u, v)


#: How far past its ends an open edge's wedge is swept before it is trimmed at
#: the end walls, in largest radii over the cosine of the wall's lean. The
#: trim fails or misses now and then, at one reach and not another
#: (measured): each is tried in turn until the part validates.
REACH = (4.0, 2.0, 6.0)

#: An end wall must face along the edge at least this much (the cosine of the
#: angle between its normal and the edge's tangent) for the sweep to reach it.
FACING = 0.2

#: How near a surface a point must be to lie on it (mm): a boolean's edges
#: and faces keep to about 1e-7.
ON_WALL = 1e-6


class _Wall:
    """One surface an open edge ends on: one face of the part, or several on
    the same surface (a wall a fuse left in pieces)."""

    def __init__(self, faces, point, tangent):
        self.faces = faces
        self.surface = faces[0].Surface
        self.flat = self.surface.TypeId == "Part::GeomPlane"
        self.point = point
        u, v = self.surface.parameter(point)
        normal = self.surface.normal(u, v)
        #: +1 or -1: which way the surface's normal points past the end.
        self.sign = 1.0 if normal.dot(tangent) > 0 else -1.0
        self.normal = normal * self.sign
        self.facing = self.normal.dot(tangent)

    def past(self, p):
        """How far ``p`` lies past the wall (negative: on the edge's side)."""
        if self.flat:
            return (p - self.point).dot(self.normal)
        u, v = self.surface.parameter(p)
        return (p - self.surface.value(u, v)).dot(self.surface.normal(u, v)) * self.sign

    def gap(self, p):
        u, v = self.surface.parameter(p)
        return (p - self.surface.value(u, v)).Length

    def holds(self, face):
        """True for a face lying on this wall's surface."""
        return all(self.gap(p) < ON_WALL
                   for p in [_inside(face)] + [x.Point for x in face.Vertexes])

    def crossing(self, p, out):
        """Where the line through ``p`` along ``out`` crosses the wall,
        within ``out``'s length either way (a wall leaning back over the edge
        is crossed behind its end), or ``None``. The first crossing: the
        line may come out of a boss narrower than the reach."""
        steps = [-1.0 + k / 16.0 for k in range(33)]
        side = [self.past(p + out * s) for s in steps]
        if side[0] >= 0:
            return None
        k = next((k for k in range(1, len(steps)) if side[k] >= 0), None)
        if k is None:
            return None
        low, high = steps[k - 1], steps[k]
        for _ in range(30):
            middle = 0.5 * (low + high)
            low, high = (middle, high) if self.past(p + out * middle) < 0 else (low, middle)
        return p + out * high

    def beyond(self, size, crossing, tangent):
        """A solid filling what lies past the wall, near the end: a slab on a
        flat wall; on a curved one, the piece of its surface the wedge
        crosses (at the points ``crossing``), pushed out along the edge's
        tangent (a solid while the piece faces along it)."""
        import Part

        if self.flat:
            return Part.Plane(self.point, self.normal).toShape(
                -size, size, -size, size).extrude(self.normal * size)
        u0, v0 = self.surface.parameter(self.point)
        bounds = self.surface.bounds()
        span = []
        for k, periodic, period in ((0, self.surface.isUPeriodic(), bounds[1] - bounds[0]),
                                    (1, self.surface.isVPeriodic(), bounds[3] - bounds[2])):
            middle = (u0, v0)[k]
            found = [self.surface.parameter(p)[k] for p in crossing]
            if periodic:  # unwrapped about the end, which the wedge straddles
                found = [middle + (f - middle + period / 2) % period - period / 2
                         for f in found]
            low, high = min(found + [middle]), max(found + [middle])
            margin = 0.25 * (high - low) + 1e-9
            low, high = low - margin, high + margin
            if not periodic:
                low, high = max(low, bounds[2 * k]), min(high, bounds[2 * k + 1])
            span.append((low, high))
        (ua, ub), (va, vb) = span
        for i in range(5):
            for j in range(5):
                normal = self.surface.normal(ua + (ub - ua) * i / 4, va + (vb - va) * j / 4)
                if normal.dot(tangent) * self.sign < FACING / 2:
                    raise Unreachable("a curved end wall turns away within the blend's width")
        return self.surface.toShape(ua, ub, va, vb).extrude(tangent * size)


class Unreachable(Exception):
    """An end wall the blend cannot be trimmed at: one it runs past (a hole
    narrower than the blend, through its edge), or a curved one turning away
    within its width."""


class _End:
    """Where an open edge ends: its last point, the edge's tangent there
    (pointing out of the edge), and the walls it meets.

    Walls meeting at the end bound the kept side together: where each lies
    on every other's kept side (a point, seen from the edge), what is kept
    is behind all; where none does (a dent), behind any. A dent of three or
    more is taken only on a concave edge (``taken``): there the blend runs on
    into it until it meets all three, where a square end left a flat face
    standing in its mouth (18 faces for 17), and OCCT fails. On a convex
    edge the trim failed BOP's check, and the square end is OCCT's part.
    """

    def __init__(self, point, tangent, walls, concave=False):
        self.point = point
        self.tangent = tangent
        self.walls = walls
        kept = [other.past(_inside(wall.faces[0])) < ON_WALL
                for wall in walls for other in walls if other is not wall]
        self.both = all(kept)
        self.taken = self.both or (not any(kept) and (len(walls) == 2 or concave))
        self.facing = min(w.facing for w in walls)

    @property
    def square(self):
        """One flat wall, square to the edge: a straight wedge ends on it."""
        return len(self.walls) == 1 and self.walls[0].flat and self.facing > 1.0 - 1e-9

    def past(self, p):
        far = [w.past(p) for w in self.walls]
        return max(far) if self.both else min(far)

    def holds(self, face):
        return any(w.holds(face) for w in self.walls)

    def beyond(self, size, section, out):
        """The solids to cut away past this end: past its walls where the
        wedge's end ``section``, carried along ``out``, crosses them. Every
        point of it must cross one: a hole narrower than the blend, through
        its edge, leaves some passing beside it (``Unreachable``)."""
        crossings = [[w.crossing(p, out) for p in section] for w in self.walls]
        if any(all(c[k] is None for c in crossings) for k in range(len(section))):
            raise Unreachable("the blend runs past its end wall")
        solids = [w.beyond(size, [c for c in found if c is not None], self.tangent)
                  for w, found in zip(self.walls, crossings, strict=True)]
        return solids if self.both else [solids[0].common(solids[1:])]


def _end_walls(shape, edge):
    """The two ends of an open edge, from its first vertex, as ``_End``\\ s;
    ``None`` when an end's walls are not one, two, a point of more, or a
    dent of more on a concave edge, or one runs nearly along the edge (the
    sweep cannot reach it)."""
    if edge.isClosed():
        return None
    first, last = _oriented(edge)
    ends = [_end(shape, edge, u, outward) for u, outward in ((first, -1.0), (last, 1.0))]
    return None if None in ends else ends


def _end(shape, edge, u, outward):
    faces = geometry.adjacent_faces(shape, edge)
    first, last = _oriented(edge)
    point = edge.valueAt(u)
    vertex = min(edge.Vertexes, key=lambda x: (x.Point - point).Length)
    others = [f for f in shape.ancestorsOfType(vertex, type(faces[0]))
              if not any(f.isSame(g) for g in faces)]
    tangent = edge.tangentAt(u) * (outward if last > first else -outward)
    tangent.normalize()
    walls = []
    for face in others:
        same = next((w for w in walls if w.holds(face)), None)
        if same is not None:
            same.faces.append(face)
        else:
            walls.append(_Wall([face], point, tangent))
    if not walls or min(w.facing for w in walls) < FACING:
        return None
    end = _End(point, tangent, walls, concave=not _convexity(shape, edge, faces))
    return end if end.taken else None


def _resurface_open(shape, edge, law, profile, ends):
    """The part with an open edge's corner replaced, ending on its end walls.

    The wedge is swept along the edge and on along its tangent past each end,
    trimmed at the end walls (a cut across it, not along a face), and its
    blend faces sewn in as a closed edge's are; what the trim leaves on a
    wall is a cap (``_sew``). So the blend ends where the wall is, as OCCT's
    does, not on the plane square to the edge: on a wall leaning out, a cut
    stopping there left a sliver standing (0.024 mm3 on a 1 mm round, 9
    faces for OCCT's 7); at a boss, a sliver or a lump.
    """
    from freecad.blend import validate

    last = None
    for reach in REACH:
        try:
            trimmed, convex, _ = _reaching_wedge(shape, edge, law, profile, ends, reach)
            name_from_edge(trimmed, shape, edge)
            blend = _blend_faces(trimmed, edge)
            caps = []
            for end in ends:
                held = [trimmed.getElement("Face%d" % i)
                        for i, f in enumerate(trimmed.Faces, start=1) if end.holds(f)]
                if not held:
                    raise RuntimeError("the trimmed blend has no clean ends")
                caps += held
            if not blend:
                raise RuntimeError("the trimmed blend has no blend face")
            result = _sew(shape, edge, _traces(shape, edge, blend), blend, caps=caps)
            verdict = validate.validate(result, shape)
            if verdict.ok:
                return result
            last = "; ".join(verdict.reasons)
        except Unreachable:
            raise
        except RuntimeError as exc:
            last = str(exc)
        except Exception as exc:  # noqa: BLE001 - OCCT's own failures, retried
            geometry.reraise_fault(exc)
            last = str(exc)
    raise RuntimeError("the blend could not be ended on its end walls (%s)" % last)


def _reaching_wedge(shape, edge, law, profile, ends, reach, span=(0.0, 1.0)):
    """The wedge over ``span`` of the edge, swept on past each end given in
    ``ends`` (``None`` for one a corner patch takes: left square) by
    ``reach``, and trimmed at that end's walls.

    Returns the solid, whether it is convex, and its first and last
    cross-sections on the edge (for a corner patch to start from).
    """
    import Part

    faces = geometry.adjacent_faces(shape, edge)
    convex = _convexity(shape, edge, faces)
    first, last = _oriented(edge)
    lo, hi = span

    def station(t):
        return edge.valueAt(first + (last - first) * t)

    def section(point, at, t):
        return profile(point, [_normal(face, at) for face in faces], law.at(t), convex,
                       law.section)

    a, b = station(lo), station(hi)
    head, tail = ends
    start = a if head is None else a + head.tangent * (reach * law.largest / head.facing)
    end = b if tail is None else b + tail.tangent * (reach * law.largest / tail.facing)
    ts = [lo + (hi - lo) * i / STATIONS for i in range(STATIONS + 1)]
    on_edge = [section(station(t), station(t), t) for t in ts]
    sections = (([] if head is None else [section(start, a, lo)]) + on_edge
                + ([] if tail is None else [section(end, b, hi)]))
    if edge.Curve.TypeId == "Part::GeomLine":
        spine = Part.Wire([Part.LineSegment(start, end).toShape()])  # one blend face
    else:
        if span != (0.0, 1.0):
            raise RuntimeError("a curved edge cannot stop short for a corner patch")
        spine = Part.Wire(([] if head is None else [Part.LineSegment(start, a).toShape()])
                          + [edge]
                          + ([] if tail is None else [Part.LineSegment(b, end).toShape()]))
    plane = _plane_of(edge)
    # A line lies in many planes and findPlane names none: hold the binormal
    # on a face's normal, square to it and fixed along it.
    axis = plane.Axis if plane is not None else _normal(faces[0], point_at(edge, 0.5))
    if edge.Curve.TypeId == "Part::GeomLine" and _constant(law):
        # Exact, and one ruled blend face: a corner patch can be filled
        # against it, where against a swept one MakeFilling is an access
        # violation (26.3, measured).
        swept = Part.makeLoft([sections[0], sections[-1]], True, True)
    else:
        pipe = Part.BRepOffsetAPI.MakePipeShell(spine)
        pipe.setBiNormalMode(axis)
        pipe.setTolerance(SWEEP_TOLERANCE, SWEEP_TOLERANCE, 1e-3)
        for wire in sections:
            pipe.add(wire, False, False)
        pipe.build()
        pipe.makeSolid()
        swept = pipe.shape()
    reached = [e for e in ends if e is not None]
    if not reached:
        return swept, convex, (on_edge[0], on_edge[-1])

    # Where the wedge crosses a curved wall: its end section, carried on along
    # the tangent as the sweep carries it.
    beyond = []
    width = max((x.Point - p).Length for wire, p in ((on_edge[0], a), (on_edge[-1], b))
                for x in wire.Vertexes)
    size = 10.0 * ((start - a).Length + (end - b).Length + law.largest + width) + edge.Length
    for e, wire, tip in ((head, on_edge[0], start), (tail, on_edge[-1], end)):
        if e is not None:
            beyond += e.beyond(size, wire.discretize(24), tip - e.point)
    # One cut, then each wall in turn, then fuzzy: on some sweeps one way
    # leaves nothing, or leaves the sweep standing past a wall (measured).
    # A G2 sweep along a spline foot into a boss lost all of itself to the
    # first wall until 1e-4 (its pieces past the walls then add up: 8.077 of
    # 10.687 kept, 1.241 and 1.370 cut).
    trims = [lambda: swept.cut(beyond)]
    if len(beyond) == 2:
        trims += [lambda: swept.cut(beyond[0]).cut(beyond[1]),
                  lambda: swept.cut(beyond[1]).cut(beyond[0])]
    trims += [lambda: swept.cut(beyond, 1e-6), lambda: swept.cut(beyond, 1e-5),
              lambda: swept.cut(beyond, 1e-4)]
    near = 2.0 * (width + max((start - a).Length, (end - b).Length))
    for trim in trims:
        try:
            trimmed = trim()
        except Part.OCCError:
            continue
        if len(trimmed.Solids) == 1 and all(
                e.past(x.Point) < ON_WALL for x in trimmed.Vertexes for e in reached
                if (x.Point - e.point).Length < near):
            return trimmed.Solids[0], convex, (on_edge[0], on_edge[-1])
    raise RuntimeError("the blend could not be trimmed at its end walls")


def _middle(edge):
    return edge.valueAt(0.5 * (edge.FirstParameter + edge.LastParameter))


def _cover_tolerances(solid):
    """Widen each edge's tolerance to cover its curves on its faces.

    A sewn tangent line has one 3D curve and a 2D curve on each face; on a
    swept B-spline face they part by up to 1.6e-6 (measured), more than the
    edge's 1e-7, and BOP's check calls that an invalid curve on surface. Twice
    the largest gap found, sampled at 200 steps, covers it.
    """
    for face in solid.Faces:
        for edge in face.Edges:
            curve, first, last = face.curveOnSurface(edge)[:3]
            gap = 0.0
            for k in range(201):
                u = first + (last - first) * k / 200
                uv = curve.value(u)
                gap = max(gap, (face.Surface.value(uv.x, uv.y) - edge.valueAt(u)).Length)
            if 2 * gap > edge.Tolerance:
                edge.fixTolerance(2 * gap)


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
    profile = profile or default_profile(shape, edge)
    faces = geometry.adjacent_faces(shape, edge)
    if not is_flat(shape, edge) and not along(shape, edge):
        return _swept(shape, edge, faces, law, profile, span)
    reaching = _reaching_ends(shape, edge, span)
    if reaching is not None:
        # An end left to its wall, not to a corner patch, and not square: the
        # wedge goes past it and is trimmed there, as a lone edge's does.
        last = None
        for reach in REACH:
            try:
                solid, convex, ends = _reaching_wedge(shape, edge, law, profile, reaching,
                                                      reach, span)
                return Wedge(solid, convex, ends, span)
            except Unreachable:
                break
            except RuntimeError as exc:
                last = exc
        if last is not None:
            raise last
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


def _constant(law):
    return all(abs(r - law.points[0][1]) < 1e-12 for _, r in law.points)


def _reaching_ends(shape, edge, span):
    """The ends of ``span`` a straight wedge must reach past to meet its
    walls (``None`` for an end a corner patch takes, or a square one), or
    ``None`` when no end needs it."""
    ends = []
    for k, (t, at) in enumerate(((span[0], 0.0), (span[1], 1.0))):
        end = None
        if t == at and not edge.isClosed():
            first, last = _oriented(edge)
            end = _end(shape, edge, first if k == 0 else last, -1.0 if k == 0 else 1.0)
        ends.append(None if end is None or end.square else end)
    return ends if any(ends) else None


def _convexity(shape, edge, faces):
    middle = point_at(edge, 0.5)
    return _is_convex(shape, middle, [_normal(face, middle) for face in faces])


def _swept(shape, edge, faces, law, profile, span):
    """The wedge along a curved edge: its profiles swept along the edge.

    The sweep's frame keeps its binormal on the normal of the edge's plane, so
    a profile side that lies on a face at every station (along a cylinder's
    axis, a cone's slope, the plane itself) stays on it in between.
    """
    import Part

    if span != (0.0, 1.0):
        raise RuntimeError("a curved edge cannot stop short for a corner patch")
    convex = _convexity(shape, edge, faces)
    constant = all(abs(r - law.points[0][1]) < 1e-12 for _, r in law.points)
    first, last = _oriented(edge)
    plane = _plane_of(edge)
    if plane is None:
        raise RuntimeError("the edge does not lie in a plane, so its wedge cannot be swept")
    axis = plane.Axis

    def section(u):
        t = (u - first) / (last - first)
        point = edge.valueAt(u)
        normals = [_normal(face, point) for face in faces]
        return profile(point, normals, law.at(t), convex, law.section)

    # A closed edge goes in two open halves, fused: a closed spine with more
    # than one section does not build on a B-spline, and one closed sweep face
    # fails BOP's check now and then (measured, 26.3).
    pieces = 2 if edge.isClosed() else 1
    low, high = sorted((edge.FirstParameter, edge.LastParameter))
    cuts = [low + (high - low) * k / pieces for k in range(pieces + 1)]
    count = 2 if constant else STATIONS + 1  # sections per piece, both ends
    solids, ends = [], []
    for a, b in zip(cuts, cuts[1:], strict=False):
        profiles = [section(a + (b - a) * i / (count - 1)) for i in range(count)]
        turns = constant and edge.Curve.TypeId == "Part::GeomCircle"
        try:
            piece = _sweep_piece(Part.Edge(edge.Curve, a, b), axis, profiles)
        except Part.OCCError:
            if not turns:
                raise
            piece = None  # where it reaches the centre, it raises or comes out bad
        if turns and (piece is None or not _solid(piece)):
            piece = _revolved(edge.Curve, a, b, profiles[0])
        solids.append(piece)
        ends += [profiles[0], profiles[-1]]
    solid = solids[0] if len(solids) == 1 else solids[0].fuse(solids[1:]).removeSplitter()
    if solid.ShapeType == "Compound" and len(solid.Solids) == 1:
        solid = solid.Solids[0]
    if solid.ShapeType != "Solid" or not solid.isValid() or solid.Volume <= 0:
        raise RuntimeError("the blend's wedge did not form a solid")
    if first > last:
        ends.reverse()
    return Wedge(solid, convex, (ends[0], ends[-1]), span)


def _solid(shape):
    return shape.ShapeType == "Solid" and shape.isValid() and shape.Volume > 0


def _revolved(circle, a, b, profile):
    """A constant section turned round a circle's axis from ``a`` to ``b``:
    the same wedge a sweep makes, but it also builds where a corner of the
    section sits on the axis (a chamfer reaching right to the centre), which
    the sweep does not (measured, 26.3)."""
    import Part

    face = Part.Face(profile)
    return face.revolve(circle.Center, circle.Axis, math.degrees(b - a)).Solids[0]


def _sweep_piece(spine, axis, profiles):
    """One open piece of a swept wedge.

    Not checked with BOP here: the wedge's sides meet its blend face at a
    zero angle along the tangent lines, and BOP reads those knife edges as
    faces crossing now and then. The finished part has no such edge, and the
    validator checks that (measured: 18 of 18 circle cases built and passed
    once a wedge check stopped turning them away).
    """
    import Part

    pipe = Part.BRepOffsetAPI.MakePipeShell(Part.Wire([spine]))
    pipe.setBiNormalMode(axis)
    pipe.setTolerance(SWEEP_TOLERANCE, SWEEP_TOLERANCE, 1e-3)
    for wire in profiles:
        pipe.add(wire, False, False)
    pipe.build()
    pipe.makeSolid()
    return pipe.shape()


def _oriented(edge):
    """The edge's parameters at its first and last vertex."""
    first, last = edge.FirstParameter, edge.LastParameter
    if not edge.isClosed() and (edge.valueAt(first) - edge.Vertexes[0].Point).Length > \
            (edge.valueAt(last) - edge.Vertexes[0].Point).Length:
        return last, first
    return first, last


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
    blend = _blend_faces(wedge, edge)
    # One face, a closed edge's two halves, or an open edge's three pieces
    # (swept on past each end, then trimmed).
    if not 1 <= len(blend) <= 3:
        return False
    index = next(i for i, e in enumerate(shape.Edges, start=1) if e.isSame(edge))
    source = shape.getElement("Edge%d" % index)
    if not source.ElementMapSize:
        return False  # FreeCAD 1.1: sub-shapes come without their names
    wedge.Tag = shape.Tag
    wedge.mapShapes([(source, face) for face in blend], [], OP)
    return True


def _blend_faces(wedge, edge):
    """The wedge's faces that do not touch the edge, as named sub-shapes."""
    return [wedge.getElement("Face%d" % i) for i, f in enumerate(wedge.Faces, start=1)
            if f.distToShape(edge)[0] > 1e-6]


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


def default_profile(shape, edge):
    """The rolling ball's cross-section for ``edge``: exact on a cylinder
    running along it (``rolled``), straight-sided otherwise."""
    if along(shape, edge):
        return rolled(geometry.adjacent_faces(shape, edge))
    return _profile


def rolled(faces, traces=None):
    """The rolling ball's section between ``faces``, a cylinder's side an arc
    on its circle, the ball touching the circle: the same at every station of
    a straight edge with the cylinder's axis its way (``along``). Or between
    the ``traces(point, normals)`` given, each ``("line", point, direction,
    normal)`` or ``("circle", centre, radius, normal)`` in the section's plane
    (a sphere's or a torus's in a half-plane through its axis)."""
    import Part

    def along_traces(point, normals):
        d = normals[0].cross(normals[1])
        d.normalize()
        found = []
        for face, n in zip(faces, normals, strict=True):
            s = face.Surface
            if s.TypeId == "Part::GeomCylinder" and abs(abs(s.Axis.dot(d)) - 1) < 1e-9:
                centre = s.Center + d * (point - s.Center).dot(d)
                found.append(("circle", centre, s.Radius, n))
            else:
                found.append(("line", point, d.cross(n), n))
        return found

    traces = traces or along_traces

    def profile(point, normals, radius, convex, section):
        sign = 1.0 if convex else -1.0
        guess = _profile(point, normals, radius, convex, geometry.CIRCULAR)
        estimate = _centre_of(guess, radius)
        offsets = []
        for kind, a, b, n in traces(point, normals):
            if kind == "line":
                offsets.append(("line", point - n * (sign * radius), b))
            else:
                out = (point - a).normalize().dot(n)  # +1: normal away from the axis
                offsets.append(("circle", a, b - sign * out * radius))
        centre = min(_meet(offsets[0], offsets[1], normals), key=lambda c: (c - estimate).Length)
        touches, sides = [], []
        for kind, a, b, n in traces(point, normals):
            if kind == "line":
                t = centre + n * (sign * radius)
                touches.append(t)
                sides.append((t, None))
            else:
                t = a + (centre - a).normalize() * b
                touches.append(t)
                sides.append((t, (a, b)))
        edges = []
        for (t, circle), first in zip(sides, (True, False), strict=True):
            if circle is None:
                edges.append(Part.LineSegment(t, point).toShape() if first
                             else Part.LineSegment(point, t).toShape())
            else:
                a, r = circle
                middle = a + ((t - a).normalize() + (point - a).normalize()).normalize() * r
                arc = Part.Arc(t, middle, point) if first else Part.Arc(point, middle, t)
                edges.append(arc.toShape())
        if section == geometry.G2:
            return _rolled_g2(point, sides, normals)
        t1, t2 = touches
        middle = centre + (point - centre).normalize() * radius
        edges.append(Part.Arc(t2, middle, t1).toShape())
        return Part.Wire(edges)

    return profile


def _rolled_g2(point, sides, normals):
    """The G2 section where a side lies on a circle: as ``_profile``'s, its
    tangent points set back ``G2_SETBACK`` times as far from the corner (along
    the circle there), but where it meets a circle its curvature is the
    circle's. A quintic's curvature at its end is 4/5 h / a^2, ``a`` its first
    pole step along the tangent and ``h`` its third pole's offset from the
    tangent line, so that pole is set ``5/4 a^2 / r`` towards the centre."""
    import Part

    d = normals[0].cross(normals[1])
    d.normalize()
    ends = []  # (tangent point, side edge, three poles from the tangent point)
    for (t, circle), first in zip(sides, (True, False), strict=True):
        if circle is None:
            t = point + (t - point) * G2_SETBACK
            run = point - t
            length = run.Length
            towards = run * (1 / length)
            bend = None
            side = (Part.LineSegment(t, point) if first else Part.LineSegment(point, t))
        else:
            a, r = circle
            u = (t - a).normalize()
            v = d.cross(u)
            if v.dot(point - t) > 0:  # turn away from the corner
                v = v * -1
            angle = (point - a).getAngle(t - a) * G2_SETBACK
            back = (point - a).normalize()
            w = d.cross(back)
            if w.dot(v) < 0:
                w = w * -1
            t = a + (back * math.cos(angle) + w * math.sin(angle)) * r
            towards = d.cross(t - a).normalize()
            if towards.dot(point - t) < 0:
                towards = towards * -1
            length = (point - t).Length
            bend = (a - t).normalize() * (1.0 / r)
            middle = a + ((t - a).normalize() + back).normalize() * r
            side = Part.Arc(t, middle, point) if first else Part.Arc(point, middle, t)
        step = length * G2_PULL / 2
        offset = (5.0 / 4.0) * step * step
        third = t + towards * (2 * step)
        if bend is not None:
            third = third + bend * offset
        ends.append((t, side.toShape(), [t, t + towards * step, third]))
    (t1, side1, poles1), (t2, side2, poles2) = ends
    curve = Part.BezierCurve()
    curve.setPoles(poles2 + poles1[::-1])
    return Part.Wire([side1, side2, curve.toShape()])


def _centre_of(wire, radius):
    """The straight-sided section's ball centre: its bend's arc centre."""
    return wire.Edges[2].Curve.Center


def _meet(one, other, normals):
    """Where two offset traces (lines or circles in the section's plane) meet."""
    d = normals[0].cross(normals[1])
    d.normalize()
    if one[0] == "circle" and other[0] == "line":
        one, other = other, one
    if one[0] == "line" and other[0] == "line":
        p, u = one[1], one[2]
        q, w = other[1], other[2]
        # p + u s = q + w t, in the plane: solve with the cross products.
        n = u.cross(w)
        s = (q - p).cross(w).dot(n) / n.dot(n)
        return [p + u * s]
    if one[0] == "line":
        p, u = one[1], one[2]
        c, r = other[1], other[2]
        u = u.normalize()
        f = p - c
        b = f.dot(u)
        disc = b * b - (f.dot(f) - r * r)
        if disc < 0:
            raise RuntimeError("the rolling ball does not fit between the faces")
        root = math.sqrt(disc)
        return [p + u * (-b + root), p + u * (-b - root)]
    c1, r1 = one[1], one[2]
    c2, r2 = other[1], other[2]
    gap = c2 - c1
    dist = gap.Length
    if dist < 1e-12 or dist > r1 + r2 or dist < abs(r1 - r2):
        raise RuntimeError("the rolling ball does not fit between the faces")
    a = (r1 * r1 - r2 * r2 + dist * dist) / (2 * dist)
    h = math.sqrt(max(r1 * r1 - a * a, 0.0))
    axis = gap * (1 / dist)
    base = c1 + axis * a
    across = d.cross(axis)
    return [base + across * h, base - across * h]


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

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
(``_resurface_open``); a straight edge whose walls lean goes the same way,
where a cut ending square to the edge left a sliver.

Where blended edges meet, every edge at that corner must be blended,
straight between flat faces, all convex or all concave: ``corner`` patches
it. Anything else is "not applicable", and the solver moves on. The result
goes through the same validator as every other strategy.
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
               if geometry.shares_vertex(a[0], b[0])]
    if meeting:
        if any(not is_flat(shape, s[0]) for pair in meeting for s in pair):
            return ("blended edges meet where a corner patch cannot go: "
                    "a curved edge runs into the corner")
        from freecad.blend import corner

        try:
            corner.plan(shape, specs, _profile)
        except corner.NotPatchable as exc:
            return "blended edges meet where a corner patch cannot go: %s" % exc
    return None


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
    if edge.Curve.TypeId == "Part::GeomLine":
        return "is straight, but not between two flat faces"
    if _plane_of(edge) is None:
        return "does not lie in a plane"
    law = _law(spec)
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
            wire = _profile(point, normals, law.largest, convex, law.section)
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
    return ("edges that lie in a plane, between faces running straight across "
            "them, meeting only at corners of straight edges where every edge is "
            "blended (%s)" % reason)


def _law(spec):
    if geometry.is_law(spec):
        return spec[1]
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
    (``_resurface_open``), where each end meets one flat wall. A straight
    edge whose walls lean is sewn in that way too. Anything else is cut.
    """
    flat = is_flat(shape, edge)
    if not flat and edge.isClosed():
        built = wedge(shape, edge, law, profile)
        name_from_edge(built.solid, shape, edge)
        return _resurface(shape, edge, built)
    if not flat or profile is None:
        walls = _end_walls(shape, edge)
        # A straight edge with square ends cuts exactly: its wedge ends on
        # the walls. Any other end leaves a sliver standing (convex) or a
        # lump or a notch (concave), so it goes past the walls and is trimmed.
        if walls is not None and (not flat or not all(
                normal.dot(tangent) > 1.0 - 1e-9 for _, tangent, normal in walls)):
            return _resurface_open(shape, edge, law, profile or _profile, walls)
    built = wedge(shape, edge, law, profile)
    name_from_edge(built.solid, shape, edge)
    result = shape.cut(built.solid) if built.convex else shape.fuse(built.solid)
    return result.removeSplitter()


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
    return _sew(shape, edge, traces, blend, caps=[], convex=built.convex)


def _traces(shape, edge, blend):
    """The blend faces' tangent lines: their edges on the faces beside ``edge``."""
    import Part

    beside = Part.Compound(geometry.adjacent_faces(shape, edge))
    return [e for face in blend for e in face.Edges if e.Length > ON_PART
            and beside.distToShape(Part.Vertex(_middle(e)))[0] < ON_PART]


def _sew(shape, edge, traces, blend, caps, convex):
    """Split the part along ``traces`` and the caps' edges, drop the strips
    between them and ``edge`` (and, convex, the end walls' pieces under the
    caps), and sew ``blend`` (and, concave, the caps) into the gap."""
    import Part

    tools = traces + [e for cap in caps for e in cap.Edges]
    split = shape.generalFuse([Part.Compound(tools)], 0.0)[0]
    strips = [f for f in split.Faces
              if any(edge.distToShape(Part.Vertex(_middle(e)))[0] < 1e-7 for e in f.Edges)]
    if len(strips) != 2:
        raise RuntimeError("the blend runs off a face beside its edge")
    corners = []
    if convex and caps:
        corners = [f for f in split.Faces if not any(f.isSame(s) for s in strips)
                   and any(c.distToShape(Part.Vertex(_inside(f)))[0] < 1e-7 for c in caps)]
        if len(corners) != len(caps):
            raise RuntimeError("the blend does not end cleanly on its end walls")
    gone = strips + corners
    shell = Part.Shell([f for f in split.Faces if not any(f.isSame(g) for g in gone)]
                       + blend + ([] if convex else caps))
    shell.sewShape()
    if shell.ShapeType != "Shell" or not shell.isClosed():
        raise RuntimeError("the blend faces did not close the part")
    solid = Part.Solid(shell)
    if solid.Volume < 0:
        solid.reverse()
    if caps:
        solid = solid.removeSplitter()  # a concave cap and its end wall are one face
    _cover_tolerances(solid)
    if not solid.isValid():
        # Where a G2 blend meets an end wall, BRepCheck has found the edge's
        # curves out of step though BOP's check passes; ShapeFix puts them
        # back (measured once in 21 open cases). The validator still judges.
        solid.fix(1e-7, 1e-7, 1e-4)
    return solid


def _inside(face):
    """A point inside ``face``: the middle of its mesh's largest triangle (its
    mesh's middle vertex can fall on the boundary)."""
    points, triangles = face.tessellate(0.05)

    def area(t):
        return ((points[t[1]] - points[t[0]]).cross(points[t[2]] - points[t[0]])).Length

    t = max(triangles, key=area)
    return (points[t[0]] + points[t[1]] + points[t[2]]) * (1.0 / 3.0)


#: How far past its ends an open edge's wedge is swept before it is trimmed at
#: the end walls, in largest radii over the cosine of the wall's lean. The
#: trim fails or misses now and then, at one reach and not another
#: (measured): each is tried in turn until the part validates.
REACH = (4.0, 2.0, 6.0)

#: An end wall must face along the edge at least this much (the cosine of the
#: angle between its normal and the edge's tangent) for the sweep to reach it.
FACING = 0.2


def _end_walls(shape, edge):
    """The one flat wall at each end of an open edge, as (wall, point, outward
    tangent) pairs from its first vertex, or ``None`` when an end has more
    walls, a curved one or one that runs nearly along the edge."""
    first, last = _oriented(edge)
    faces = geometry.adjacent_faces(shape, edge)
    walls = []
    for u, outward in ((first, -1.0), (last, 1.0)):
        point = edge.valueAt(u)
        vertex = min(edge.Vertexes, key=lambda v, p=point: (v.Point - p).Length)
        others = [f for f in shape.ancestorsOfType(vertex, type(faces[0]))
                  if not any(f.isSame(g) for g in faces)]
        if len(others) != 1 or others[0].Surface.TypeId != "Part::GeomPlane":
            return None
        tangent = edge.tangentAt(u) * (outward if last > first else -outward)
        tangent.normalize()
        normal = others[0].Surface.Axis
        if normal.dot(tangent) < 0:
            normal = -normal
        if normal.dot(tangent) < FACING:
            return None
        walls.append((point, tangent, normal))
    return walls


def _resurface_open(shape, edge, law, profile, walls):
    """The part with an open edge's corner replaced, ending on its end walls.

    The wedge is swept along the edge and on along its tangent past each end,
    trimmed at the end walls' planes (a cut across it, not along a face), and
    its blend faces sewn in as a closed edge's are; what the trim leaves on
    each wall's plane is a cap, taken out of the wall (convex) or added to it
    (concave). So the blend ends where the wall is, as OCCT's does, not on
    the plane square to the edge: on a wall leaning out, a cut stopping there
    left a sliver standing (0.024 mm3 on a 1 mm round, 9 faces for OCCT's 7).
    """
    from freecad.blend import validate

    last = None
    for reach in REACH:
        try:
            trimmed, convex = _reaching_wedge(shape, edge, law, profile, walls, reach)
            name_from_edge(trimmed, shape, edge)
            blend = _blend_faces(trimmed, edge)
            caps = [trimmed.getElement("Face%d" % i)
                    for i, f in enumerate(trimmed.Faces, start=1)
                    if any(_on_plane(f, point, normal) for point, _, normal in walls)]
            if len(caps) != 2 or not blend:
                raise RuntimeError("the trimmed blend has no clean ends")
            result = _sew(shape, edge, _traces(shape, edge, blend), blend,
                          caps=caps, convex=convex)
            verdict = validate.validate(result, shape)
            if verdict.ok:
                return result
            last = "; ".join(verdict.reasons)
        except RuntimeError as exc:
            last = str(exc)
        except Exception as exc:  # noqa: BLE001 - OCCT's own failures, retried
            geometry.reraise_fault(exc)
            last = str(exc)
    raise RuntimeError("the blend could not be ended on its end walls (%s)" % last)


def _on_plane(face, point, normal):
    if face.Surface.TypeId != "Part::GeomPlane":
        return False
    return (abs(abs(face.Surface.Axis.dot(normal)) - 1.0) < 1e-9
            and abs((face.Surface.Position - point).dot(normal)) < 1e-7)


def _reaching_wedge(shape, edge, law, profile, walls, reach):
    """The wedge swept past both ends by ``reach``, trimmed at the walls."""
    import Part

    faces = geometry.adjacent_faces(shape, edge)
    convex = _convexity(shape, edge, faces)
    first, last = _oriented(edge)
    (a, ta, na), (b, tb, nb) = walls
    la = reach * law.largest / na.dot(ta)
    lb = reach * law.largest / nb.dot(tb)
    start, end = a + ta * la, b + tb * lb

    def section(point, at, t):
        return profile(point, [_normal(face, at) for face in faces], law.at(t), convex,
                       law.section)

    sections = [section(start, a, 0.0)]
    for i in range(STATIONS + 1):
        t = i / STATIONS
        point = edge.valueAt(first + (last - first) * t)
        sections.append(section(point, point, t))
    sections.append(section(end, b, 1.0))
    if edge.Curve.TypeId == "Part::GeomLine":
        spine = Part.Wire([Part.LineSegment(start, end).toShape()])  # one blend face
    else:
        spine = Part.Wire([Part.LineSegment(start, a).toShape(), edge,
                           Part.LineSegment(b, end).toShape()])
    plane = _plane_of(edge)
    # A line lies in many planes and findPlane names none: hold the binormal
    # on a face's normal, square to it and fixed along it.
    axis = plane.Axis if plane is not None else _normal(faces[0], point_at(edge, 0.5))
    pipe = Part.BRepOffsetAPI.MakePipeShell(spine)
    pipe.setBiNormalMode(axis)
    pipe.setTolerance(SWEEP_TOLERANCE, SWEEP_TOLERANCE, 1e-3)
    for wire in sections:
        pipe.add(wire, False, False)
    pipe.build()
    pipe.makeSolid()
    swept = pipe.shape()

    size = 10.0 * (la + lb + law.largest) + edge.Length
    beyond = [Part.Plane(point, normal).toShape(-size, size, -size, size).extrude(normal * size)
              for point, _, normal in walls]
    # One cut, then each wall in turn, then fuzzy: on some sweeps one way
    # leaves nothing, or leaves the sweep standing past a wall (measured).
    for trim in (lambda: swept.cut(beyond), lambda: swept.cut(beyond[0]).cut(beyond[1]),
                 lambda: swept.cut(beyond[1]).cut(beyond[0]),
                 lambda: swept.cut(beyond, 1e-6), lambda: swept.cut(beyond, 1e-5)):
        try:
            trimmed = trim()
        except Part.OCCError:
            continue
        if len(trimmed.Solids) == 1 and all(
                (v.Point - point).dot(normal) < 1e-6
                for v in trimmed.Vertexes for point, _, normal in walls):
            return trimmed.Solids[0], convex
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
    profile = profile or _profile
    faces = geometry.adjacent_faces(shape, edge)
    if not is_flat(shape, edge):
        return _swept(shape, edge, faces, law, profile, span)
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
    axis = _plane_of(edge).Axis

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
        solids.append(_sweep_piece(Part.Edge(edge.Curve, a, b), axis, profiles))
        ends += [profiles[0], profiles[-1]]
    solid = solids[0] if len(solids) == 1 else solids[0].fuse(solids[1:]).removeSplitter()
    if solid.ShapeType == "Compound" and len(solid.Solids) == 1:
        solid = solid.Solids[0]
    if solid.ShapeType != "Solid" or not solid.isValid() or solid.Volume <= 0:
        raise RuntimeError("the blend's wedge did not form a solid")
    if first > last:
        ends.reverse()
    return Wedge(solid, convex, (ends[0], ends[-1]), span)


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

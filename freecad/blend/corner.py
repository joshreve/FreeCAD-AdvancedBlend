# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Corner patches: where surface-built blends meet at a vertex.

Each blend stops short of the corner, at a cross-section, so the hole left at
the corner is bounded by exact curves: the blends' end arcs (or G2 curves).
The setback is where the blends' strips on each face cross, so the arcs meet
end to end and the hole is an N-sided curved polygon. ``MakeFilling`` covers it
with a patch tangent (G1) to every blend it borders. Blends of different sizes
cross each neighbour at a different distance along the edge: such a blend
ends on a slanted plane through its two crossings instead (an ellipse on a
circular blend, exact), so the end curves still meet end to end.

What did not work, and why this does (measured, 26.3): a patch filling a hole
cut by a sphere round the vertex has intersection curves for its boundary,
which the patch only approximates, and BOP rejects the shared edges
(InvalidCurveOnSurface) at any tolerance that sewing gives them. Bounded by
the blends' own end curves, and with the wedges' blend faces as supports, the
patch strays about 2e-4 at most on a 2 mm corner: its edges get a tolerance
that covers that gap as BOP measures it, never above :data:`MAX_TOLERANCE`.

Scope: every edge at the vertex blended, all convex or all concave
(circular or G2), of any sizes, constant or not. Straight between flat faces,
the crossings are worked out on the faces (``_setbacks``). With a curved edge
at the corner (an arc on a cylinder's rim, and the seam down the cylinder
beside it, ``surface.along``), they are found on the wedges themselves: where
neighbouring blends' tangent lines cross on each face (``_general_slants``),
each wedge trimmed at the plane through its two crossings.
Radius laws too: each blend's end curve is given to ``MakeFilling`` as its
support face's own edge. A copy of it (the profile's) has no curve on the
face, and against a lofted law blend that was an access violation in
``build``. Anything outside scope is not applicable, and the solver moves on.
"""
import math

from freecad.blend import geometry

#: The largest tolerance a patch's edges may be given to cover its gap to the
#: blends around it, in mm. A patch that needs more is refused.
MAX_TOLERANCE = 1e-3

#: Fixed-point passes for the setbacks (the end radius may depend on where
#: the blend stops, and that on the end radius; constant blends settle in two).
#: Under a law each pass shrinks the error by about the law's slope: 0.2 on a
#: 10 mm edge's bulge 2-3-2, still 6e-4 out after 6 passes, the wedges' ends
#: then not meeting. Unsettled after these, the corner is refused.
PASSES = 60


class NotPatchable(Exception):
    """This corner is outside what corner patches handle."""


class Corner:
    """A vertex where blended edges meet: ``members`` are ``(spec_index, end)``
    pairs, ``end`` 0 for the edge's first vertex and 1 for its last."""

    def __init__(self, vertex, members, convex, faces=(), general=False):
        self.vertex = vertex
        # A curved edge or face at the corner: the crossings are found on the
        # wedges themselves when they are built (``_general_slants``).
        self.general = general
        self.members = members
        self.convex = convex
        self.faces = list(faces)  # the flat faces meeting there
        self.setbacks = {}  # (spec_index, end) -> distance from the vertex
        # (spec_index, end) -> (point, normal): the slanted plane a blend
        # ends on where its neighbours differ in size, the normal away from
        # the vertex; its wedge starts at ``setbacks``, short of the plane.
        self.slants = {}
        self.reach = {}  # (spec_index, end) -> farthest the end goes along the edge
        self.around = None  # (centre, radius): where a general corner's trims reach


def plan(shape, specs, profile):
    """The corners to patch, with their setbacks; raises :class:`NotPatchable`.

    ``profile`` is the surface builder's cross-section, used to measure how
    wide each blend's strip is on each face.
    """
    import Part

    from freecad.blend import surface

    corners = []
    seen = []
    for _i, spec in enumerate(specs):
        for _end, vertex in ((0, spec[0].Vertexes[0]), (1, spec[0].Vertexes[-1])):
            if any(vertex.isSame(v) for v in seen):
                continue
            meeting = [(j, _end_at(other[0], vertex)) for j, other in enumerate(specs)
                       if _end_at(other[0], vertex) is not None]
            if len(meeting) < 2:
                continue
            if len(meeting) == 2 and surface.smooth_join(specs[meeting[0][0]][0],
                                                         specs[meeting[1][0]][0]):
                continue  # one runs on into the other: no corner
            seen.append(vertex)
            at_vertex = shape.ancestorsOfType(vertex, Part.Edge)
            unblended = [e for e in at_vertex
                         if not any(e.isSame(specs[j][0]) for j, _ in meeting)]
            if unblended:
                raise NotPatchable("a blended edge meets an unblended one at a corner")
            if len(meeting) < 3:
                raise NotPatchable("only two edges meet at the corner")
            faces = shape.ancestorsOfType(vertex, Part.Face)
            kinds = set()
            for j, _ in meeting:
                edge = specs[j][0]
                kinds.add(surface._convexity(shape, edge, geometry.adjacent_faces(shape, edge)))
            if len(kinds) != 1:
                raise NotPatchable("convex and concave edges meet at the corner")
            general = any(not surface.is_flat(shape, specs[j][0]) for j, _ in meeting)
            corner = Corner(vertex.Point, meeting, kinds.pop(), faces, general)
            if general:
                _general(shape, specs, corner, faces)
            else:
                _setbacks(shape, specs, corner, faces, profile)
            corners.append(corner)
    _check_ends(shape, specs, corners)
    _check_lengths(specs, corners)
    return corners


#: Where a wedge into a general corner starts, short of the vertex (mm): its
#: end is then trimmed at a plane through its crossings, well past this. Not
#: at the vertex itself, where a straight wedge would reach for end walls.
START = 1e-3


def _general(shape, specs, corner, faces):
    """A corner with a curved edge or face: each face must join two blends;
    the straight wedges start just short of the vertex, the swept ones run to
    it (a sweep follows the whole edge)."""
    from freecad.blend import surface

    for face in faces:
        joined = [j for j, _ in corner.members
                  if any(e.isSame(specs[j][0]) for e in face.Edges)]
        if len(joined) != 2:
            raise NotPatchable("a face at the corner does not join two blends")
    for (j, end) in corner.members:
        edge = specs[j][0]
        if surface.is_flat(shape, edge) or surface.along(shape, edge):
            corner.setbacks[(j, end)] = START


def _check_ends(shape, specs, corners):
    """A swept edge running into a general corner must end at corners both
    ways: its sweep stops square at a free end, and there it would leave a
    sliver against a wall that is not."""
    from freecad.blend import surface

    for i, spec in enumerate(specs):
        edge = spec[0]
        if surface.is_flat(shape, edge) or surface.along(shape, edge):
            continue
        ends = [end for c in corners for (j, end) in c.members if j == i]
        if not ends:
            continue
        for end in {0, 1} - set(ends):
            vertex = edge.Vertexes[0] if end == 0 else edge.Vertexes[-1]
            # Running on into another blended edge is no free end: both
            # sweeps stop square there, where they meet.
            if not any(k != i and _end_at(other[0], vertex) is not None
                       and surface.smooth_join(edge, other[0])
                       for k, other in enumerate(specs)):
                raise NotPatchable("a curved edge runs into a corner at one end only")


def _end_at(edge, vertex):
    if edge.Vertexes[0].isSame(vertex):
        return 0
    if edge.Vertexes[-1].isSame(vertex):
        return 1
    return None


def _direction(edge, end):
    """Unit vector along ``edge``, away from its ``end`` vertex."""
    a, b = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
    d = (b - a) if end == 0 else (a - b)
    d.normalize()
    return d


def _t(edge, end, setback):
    return setback / edge.Length if end == 0 else 1.0 - setback / edge.Length


def _width(shape, spec, end, t, face, profile):
    """How far from the edge this blend's strip reaches on ``face`` at ``t``."""
    from freecad.blend import surface

    edge = spec[0]
    faces = geometry.adjacent_faces(shape, edge)
    a, b = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
    middle = (a + b) * 0.5
    normals = [surface._normal(f, middle) for f in faces]
    convex = surface._is_convex(shape, middle, normals)
    law = surface._law(spec)
    point = a + (b - a) * t
    wire = profile(point, normals, law.at(t), convex, law.section)
    plane = face.Surface
    for v in wire.Vertexes:
        if v.Point.distanceToPoint(point) > 1e-9 and \
                plane.projectPoint(v.Point, "LowerDistance") < 1e-7:
            return v.Point.distanceToPoint(point)
    raise NotPatchable("could not find a blend's strip on its face")


def _setbacks(shape, specs, corner, faces, profile):
    """Stop each blend where the next one's strip crosses it, on each face.

    On a face between edges i and j at angle theta, with strip widths w_i and
    w_j, the strips' inner borders cross at s_i = (w_j + w_i cos theta) /
    sin theta along edge i. Both blends ending there, their end curves share
    that point. Under a law the widths depend on where the strips cross,
    face by face (a slanted end crosses its two neighbours at different
    stations), so this is repeated until every crossing settles.

    Where the two crossings of a blend are at different distances (its
    neighbours differ in size), it ends on the plane through both, slanted
    the least from square (``Corner.slants``). Measured on a box corner
    (1, 2, 3): the patch strays 4.6e-4 at most, BOP clean; the old square
    ends, one distance, left straight pieces on the faces and 1-3e-3.
    """
    members = corner.members
    stations = {}  # (spec_index, end, face) -> where its strip crosses the other's there
    for (j, end) in members:
        for face in faces:
            if any(e.isSame(specs[j][0]) for e in face.Edges):
                stations[(j, end, _key(face))] = 0.0
    crossings = {}
    for _ in range(PASSES):
        widths = {}
        for (j, end, key) in stations:
            face = next(f for f in faces if _key(f) == key)
            t = _t(specs[j][0], end, stations[(j, end, key)])
            widths[(j, end, key)] = _width(shape, specs[j], end, t, face, profile)
        new = {}
        moved = {}
        crossings = {}
        for (i, end) in members:
            edge = specs[i][0]
            d_i = _direction(edge, end)
            best = 0.0
            found = []
            for face in faces:
                if not any(e.isSame(edge) for e in face.Edges):
                    continue
                other = [(j, e2) for (j, e2) in members if j != i
                         and any(e.isSame(specs[j][0]) for e in face.Edges)]
                if len(other) != 1:
                    raise NotPatchable("a face at the corner does not join two blends")
                j, e2 = other[0]
                theta = d_i.getAngle(_direction(specs[j][0], e2))
                if not 1e-3 < theta < math.pi - 1e-3:
                    raise NotPatchable("two blended edges meet nearly in line")
                w_i = widths[(i, end, _key(face))]
                w_j = widths[(j, e2, _key(face))]
                s = (w_j + w_i * math.cos(theta)) / math.sin(theta)
                moved[(i, end, _key(face))] = s
                best = max(best, s)
                d_j = _direction(specs[j][0], e2)
                found.append((s, corner.vertex + (d_i * w_j + d_j * w_i) * (1 / math.sin(theta))))
            new[(i, end)] = best
            crossings[(i, end)] = found
        settled = all(abs(moved[k] - stations[k]) < 1e-9 for k in stations)
        stations = moved
        setbacks = new
        if settled:
            break
    else:
        raise NotPatchable("the blends' stopping points at the corner do not settle")
    corner.setbacks = setbacks
    corner.reach = dict(setbacks)
    for member in members:
        found = crossings[member]
        if len(found) != 2 or abs(found[0][0] - found[1][0]) < 1e-9:
            continue
        d = _direction(specs[member[0]][0], member[1])
        a, b = found[0][1], found[1][1]
        chord = b - a
        chord.normalize()
        normal = d - chord * d.dot(chord)
        normal.normalize()
        # Where the plane meets the edge, and the crossings: the wedge's
        # cross-section lies between them, so the plane cuts it in that range.
        reaches = [(a - corner.vertex).dot(d), (b - corner.vertex).dot(d),
                   (a - corner.vertex).dot(normal) / d.dot(normal)]
        corner.slants[member] = (a, normal)
        corner.setbacks[member] = 0.5 * max(min(reaches), 0.0)
        corner.reach[member] = max(reaches)


def _key(face):
    c = face.CenterOfMass
    return (round(c.x, 6), round(c.y, 6), round(c.z, 6))


def _check_lengths(specs, corners):
    for i, spec in enumerate(specs):
        total = sum(c.reach.get((i, end), 0.0) for c in corners for end in (0, 1))
        if total >= spec[0].Length - 1e-6:
            raise NotPatchable("an edge is too short for the corners at its ends")


def span(specs, corners, index):
    """The fractions of edge ``index`` its wedge covers, corners left out."""
    edge = specs[index][0]
    first, last = 0.0, 1.0
    for corner in corners:
        if (index, 0) in corner.setbacks:
            first = _t(edge, 0, corner.setbacks[(index, 0)])
        if (index, 1) in corner.setbacks:
            last = _t(edge, 1, corner.setbacks[(index, 1)])
    return first, last


def build(shape, specs, wedges, corners):
    """Apply the wedges, then patch each corner. Returns the solid.

    ``wedges`` are ``surface.Wedge`` objects, one per spec, already truncated
    by :func:`span`; a slanted end is trimmed here, at its plane.
    """
    import Part

    size = 4 * shape.BoundBox.DiagonalLength
    solids = [w.solid for w in wedges]
    for corner in corners:
        if corner.general:
            _general_slants(shape, specs, solids, corner)
    for corner in corners:
        for (i, _end), (point, normal) in corner.slants.items():
            around = corner.around if corner.general else None
            solids[i] = _trimmed(solids[i], point, normal, size, around)
    convex = [s for s, w in zip(solids, wedges, strict=True) if w.convex]
    concave = [s for s, w in zip(solids, wedges, strict=True) if not w.convex]
    base = shape
    # Fused first: touching at the corner, law wedges cut at once left the
    # part whole (26.3), each alone and their union cut right.
    if convex:
        base = base.cut(convex[0].fuse(convex[1:]) if len(convex) > 1 else convex[0])
    if concave:
        base = base.fuse(concave[0].fuse(concave[1:]) if len(concave) > 1 else concave[0])
    caps = []
    patches = []
    for corner in corners:
        boundary = []
        for (i, end) in corner.members:
            w = wedges[i]
            blend = _blend_face(solids[i], specs[i][0])
            if (i, end) in corner.slants:
                cap = _cap(solids[i], *corner.slants[(i, end)], around=corner.around)
                caps.append(cap)
                boundary.append((_shared(cap, blend), blend))
                continue
            profile = w.ends[0] if end == 0 else w.ends[-1]
            caps.append(Part.Face(profile))
            boundary.append((_own(blend, _bend(profile, specs[i][0])), blend))
        sections = {surface_law(specs[i]).section for i, _ in corner.members}
        patches.append(_patch(boundary, SLANTED if corner.slants else
                              geometry.G2 if geometry.G2 in sections else geometry.CIRCULAR))

    kept = [f for f in base.Faces if not _covered(f, caps, corners)]
    shell = Part.Shell(kept + patches)
    shell.sewShape()
    solid = Part.Solid(shell)
    if solid.Volume < 0:
        solid.reverse()
    return _settle(solid, patches)


def surface_law(spec):
    from freecad.blend import surface

    return surface._law(spec)


def _bend(profile, edge):
    """The profile's curved edge: the one not touching the blended edge."""
    for e in profile.Edges:
        if e.distToShape(edge)[0] > 1e-9:
            return e
    raise RuntimeError("a blend's end has no curve")


def _general_slants(shape, specs, solids, corner):
    """Each blend's end plane at a general corner, through the points where
    its wedge's tangent lines cross its neighbours' on the two faces it
    shares with them; the plane holds the edge's tangent there as nearly as
    it can (square to the edge when both crossings are at one station)."""

    lines = {}  # (member, face key) -> the wedge's tangent line on that face
    for (i, end) in corner.members:
        blend = _blend_face(solids[i], specs[i][0])
        for face in corner.faces:
            if not any(e.isSame(specs[i][0]) for e in face.Edges):
                continue
            on = [e for e in blend.Edges if _lies_on(e, face)]
            if len(on) != 1:
                raise RuntimeError("could not find a blend's tangent line on a face at a corner")
            lines[((i, end), _key(face))] = on[0]
    found = {m: [] for m in corner.members}
    for face in corner.faces:
        pair = [m for m in corner.members if (m, _key(face)) in lines]
        one, other = (lines[(m, _key(face))] for m in pair)
        gap, points, _ = one.distToShape(other)
        if gap > 1e-6:
            raise RuntimeError("two blends' tangent lines do not cross at a corner")
        # The nearest crossing: an arc's line can cross a neighbour's again
        # at the arc's other end (a D's flat, both corners).
        point = min((p for p, _ in points), key=lambda p: p.distanceToPoint(corner.vertex))
        for m in pair:
            found[m].append(point)
    far = 0.0
    for (i, end), (a, b) in found.items():
        edge = specs[i][0]
        u = 0.5 * (edge.Curve.parameter(a) + edge.Curve.parameter(b))
        d = edge.tangentAt(u)
        first, last = edge.FirstParameter, edge.LastParameter
        if edge.valueAt(last).distanceToPoint(corner.vertex) < \
                edge.valueAt(first).distanceToPoint(corner.vertex):
            d = d * -1.0  # away from the vertex, at the parameters' far end
        chord = b - a
        chord.normalize()
        normal = d - chord * d.dot(chord)
        normal.normalize()
        corner.slants[(i, end)] = (a, normal)
        far = max(far, (a - corner.vertex).Length, (b - corner.vertex).Length)
    # Trimmed within reach of the vertex only: a half-space would also take
    # off the far end of a wedge on an arc that turns back on itself.
    corner.around = (corner.vertex, 3 * far)


def _lies_on(edge, face):
    surface = face.Surface
    for k in (1, 2, 3):
        p = edge.valueAt(edge.FirstParameter + (edge.LastParameter - edge.FirstParameter) * k / 4)
        u, v = surface.parameter(p)
        if (surface.value(u, v) - p).Length > 1e-6:
            return False
    return True


def _trimmed(solid, point, normal, size, around=None):
    """``solid`` with the side of the plane toward the corner taken off
    (within ``around``'s ball, ``(centre, radius)``, if given)."""
    import Part

    plane = Part.makePlane(2 * size, 2 * size, point, normal)
    plane.translate(point - plane.CenterOfMass)
    tool = plane.extrude(normal * -size)
    if around is not None:
        tool = tool.common(Part.makeSphere(around[1], around[0]))
    kept = solid.cut(tool)
    if len(kept.Solids) != 1:
        raise RuntimeError("a blend's slanted end did not leave one solid")
    return kept.Solids[0]


def _cap(solid, point, normal, around=None):
    """The trimmed wedge's face on its slanted plane (near the corner, for a
    general one: a D's arc ends on the same plane at both of its corners)."""
    import Part

    # On the plane, not through the crossing: a law's loft runs between its
    # stations a little off the strip border the crossing was found on.
    caps = [f for f in solid.Faces if f.Surface.TypeId == "Part::GeomPlane"
            and abs(abs(f.Surface.Axis.dot(normal)) - 1) < 1e-9
            and abs((f.Surface.Position - point).dot(normal)) < 1e-7
            and (around is None or f.distToShape(Part.Vertex(around[0]))[0] < around[1])]
    if len(caps) != 1:
        raise RuntimeError("could not find a blend's slanted end (%d faces on its plane)"
                           % len(caps))
    return caps[0]


def _shared(cap, blend):
    """The end curve: the edge the cap shares with the blend face."""
    for edge in cap.Edges:
        if any(edge.isSame(e) for e in blend.Edges):
            return edge
    raise RuntimeError("a blend's slanted end has no curve")


def _own(face, curve):
    """``face``'s own edge along ``curve``: ``MakeFilling`` needs the edge's
    curve on its support, which a copy lacks (against a lofted law blend,
    an access violation)."""
    for edge in face.Edges:
        if edge.distToShape(curve)[0] < 1e-7 and abs(edge.Length - curve.Length) < 1e-6:
            return edge
    raise RuntimeError("a blend's end curve is not an edge of its face")


def _blend_face(solid, edge):
    faces = [f for f in solid.Faces if f.distToShape(edge)[0] > 1e-6]
    if len(faces) != 1:
        raise RuntimeError("could not find a wedge's blend face")
    return faces[0]


#: ``MakeFilling``'s resolution (degree, points per curve, iterations) and
#: approximation (largest degree, segments; ``None``: its default), by
#: section. Measured on a box with every edge at 2 (26.3): at degree 3 a G2
#: corner's patch edges sit 1e-3 from its blends, at the cap; degree 4 with a
#: finer approximation leaves 6.8e-5, OCCT's own range, for 0.4 s more. A
#: circular corner stays at degree 3 (3.5e-4): degree 4 strays further from
#: the rolling ball's sphere (volume 1e-4 off OCCT's, from 4e-5). Higher
#: settings were not better: some failed BOP. A corner of different sizes,
#: its ends slanted, at degree 3 with the finer approximation, circular or
#: G2: the others failed BOP or strayed past the cap on one case or another
#: (a box corner 0.5, 3, 1.5; a corner at 37 degrees; a G2 box 1, 2, 3).
SLANTED = "slanted"
PATCH = {
    "circular": ((3, 30, 3, False), None),
    "g2": ((4, 30, 3, False), (10, 15)),
    SLANTED: ((3, 30, 3, False), (10, 15)),
}


def _patch(boundary, section):
    import Part

    resolution, approximation = PATCH[section]
    fill = Part.BRepOffsetAPI.MakeFilling()
    fill.setResolParam(*resolution)
    fill.setConstrParam(1e-6, 1e-6, 0.001, 0.01)  # G2 needs these to fit
    if approximation is not None:
        fill.setApproxParam(*approximation)
    for curve, support in boundary:
        fill.add(curve, support, 1, True)
    fill.build()
    return fill.shape().Faces[0]


def _covered(face, caps, corners):
    """True for a face the patches replace: a wedge's end showing, or the bit
    of a face between two blends' strips at a corner."""
    if face.Surface.TypeId == "Part::GeomPlane":
        centre = face.CenterOfMass
        for cap in caps:
            if cap.isInside(centre, 1e-7, True) and \
                    face.common(cap).Area > 0.99 * face.Area:
                return True
    for corner in corners:
        others = [v for v in face.Vertexes if v.Point.distanceToPoint(corner.vertex) > 1e-7]
        if len(others) < len(face.Vertexes) and \
                all(any(cap.distToShape(v)[0] < 1e-7 for cap in caps) for v in others):
            return True
    return False


def _settle(solid, patches):
    """Give the patches' edges the tolerance that covers their gaps.

    The gap is what BOP's InvalidCurveOnSurface check measures: how far each
    edge's 3D curve runs from its curve on each face it bounds. Validation's
    BOP check then confirms it.
    """
    import Part
    from Part import ShapeFix

    keys = {_surface_key(p) for p in patches}
    fixer = ShapeFix.ShapeTolerance()
    for face in solid.Faces:
        if _surface_key(face) not in keys:
            continue
        for edge in face.Edges:
            gap = max(_gap(edge, f) for f in solid.ancestorsOfType(edge, Part.Face))
            if gap > MAX_TOLERANCE:
                raise RuntimeError(
                    "a corner patch strays %.1g mm from the blends around it (at most "
                    "%g allowed)" % (gap, MAX_TOLERANCE))
            need = min(max(gap * MARGIN, 1e-7), MAX_TOLERANCE)
            if need > edge.Tolerance:
                fixer.setTolerance(edge, need)
    return solid


#: How much more than its measured gap an edge's tolerance is made (up to
#: the cap: the validator's BOP check has the last word).
MARGIN = 1.5

#: Points along an edge at which its gap is measured, then the worst one's
#: neighbourhood again, ``REFINE`` times: a patch's gap can peak sharply
#: between samples (a box with edges 1, 2, 3: 1.0e-4 at 41 points, 1.53e-4
#: at 801, and BOP measures the peak).
SAMPLES = 41
REFINE = 4


def _surface_key(face):
    """Sewing copies faces; a patch's surface (its poles) stays as it was."""
    surface = face.Surface
    if surface.TypeId != "Part::GeomBSplineSurface":
        return None
    first = surface.getPole(1, 1)
    last = surface.getPole(surface.NbUPoles, surface.NbVPoles)
    return (surface.NbUPoles, surface.NbVPoles,
            tuple(round(c, 9) for c in first), tuple(round(c, 9) for c in last))


def _gap(edge, face):
    found = face.curveOnSurface(edge)
    if found is None:
        return 0.0
    curve, first, last = found
    surface = face.Surface

    def gap(t):
        uv = curve.value(t)
        return surface.value(uv.x, uv.y).distanceToPoint(edge.valueAt(t))

    lo, hi = first, last
    worst = (0.0, first)
    for _ in range(REFINE + 1):
        step = (hi - lo) / (SAMPLES - 1)
        worst = max([worst] + [(gap(lo + step * k), lo + step * k) for k in range(SAMPLES)])
        lo, hi = max(first, worst[1] - step), min(last, worst[1] + step)
    return worst[0]

# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Bridges: making a blend that does not fit as asked, fit.

When the faces round an edge cannot hold the blend asked for (``diagnosis``
says why), the solver no longer just refuses. It builds intermediate geometry
that makes the blend possible, the way the person would by remodelling:

======  =====================================================  =============
recipe  what it does                                           result
======  =====================================================  =============
R1      suppress the hole or boss in the way, blend, restore   exact
R2      blend against the extended faces, trimming what is in   exact blend,
        the way (the surface builder, past pre-flight)          changed
                                                                neighbour
R3      cliff: ride over the face's far edge instead of         exact radius
        rolling off it
R4      full round: one blend across a narrow face             approximate
R5      fit the radius to the room there is, along the edge    approximate
======  =====================================================  =============

The exact ones are strategies like any other (``bridge_r1`` ... ``bridge_r3``),
tried after the ordinary ones, so they get the same validation, crash
isolation and "try last time's strategy first". Each also checks that nothing
changed outside the blend's zone before it returns. R1 also rejoins an edge a
hole splits (``rejoined``), tried before the plain ways: they succeed there,
but end each piece square at the hole.

The approximate ones change what was asked, so they are never built without
the person's say: ``suggest`` returns them, validated, for the panel to offer.
"""
import math
from dataclasses import dataclass, field

from freecad.blend import diagnosis, geometry, surface

#: A suggested radius stays this far inside the room measured.
FIT_MARGIN = 0.97

#: How far, in radii, a blend may change the part from its edge. A right
#: angled rolling ball reaches r * sqrt(2); a cliff or full round a little more.
ZONE = 2.2


class Unchanged(Exception):
    """A bridge changed the part outside the blend's zone."""


# --- The zone check ------------------------------------------------------------

def changed_outside(result, source, specs, zone=ZONE):
    """How far from the requested edges the result differs from the source.

    Returns ``(distance, limit)``: the farthest point of the difference from
    any requested edge, and how far a blend of these radii may reach. Anything
    a restore cut wrongly, or an extension ran into, shows up here.
    """
    import Part

    reach = max(geometry.largest(spec) for spec in specs) * zone + 1e-6
    edges = Part.makeCompound([spec[0] for spec in specs])
    farthest = 0.0
    for piece in (result.cut(source), source.cut(result)):
        for solid in piece.Solids:
            if solid.Volume < 1e-9:
                continue
            points = [v.Point for v in solid.Vertexes]
            for edge in solid.Edges:
                points += edge.discretize(Number=5)
            for point in points:
                farthest = max(farthest, Part.Vertex(point).distToShape(edges)[0])
    return farthest, reach


def _guard(result, source, specs, zone=ZONE):
    distance, limit = changed_outside(result, source, specs, zone)
    if distance > limit:
        raise Unchanged("the bridge changed the part %.3g from the edges, outside the "
                        "blend's reach of %.3g" % (distance, limit))
    return result


# --- R1: suppress, blend, restore ---------------------------------------------

def _features(shape, found):
    """Face sets to suppress: each hole or boss in the way, each sliver."""
    sets = []
    for item in found:
        if item.kind == diagnosis.OBSTACLE and item.blocker is not None:
            faces = diagnosis.feature_faces(shape, item.face, item.blocker)
            if faces and not any(_same_set(faces, s) for s in sets):
                sets.append(faces)
    return sets


def _same_set(a, b):
    return len(a) == len(b) and all(any(x.isSame(y) for y in b) for x in a)


def _suppress(shape, faces):
    """``shape`` without the feature, and the volumes that took: (S', added, removed)."""
    suppressed = shape.defeaturing(faces)
    if suppressed.isNull() or not suppressed.isValid() or len(suppressed.Solids) != 1:
        raise RuntimeError("the feature could not be suppressed")
    return suppressed, suppressed.cut(shape), shape.cut(suppressed)


def _mouths(added, shape):
    """The hole's walls and its mouths: ``added``'s faces on ``shape``, and
    the rest, which close it where it opened."""
    walls, mouths = [], []
    for face in added.Faces:
        point = surface._inside(face)
        (walls if shape.distToShape(_vertex(point))[0] < 1e-7 else mouths).append(face)
    return walls, mouths


def _vertex(point):
    import Part
    return Part.Vertex(point)


def _along(walls, direction, tolerance=1e-7):
    """Do the walls run straight along ``direction``: cylinders about it,
    planes along it (or across it, a floor)?"""
    for face in walls:
        kind = face.Surface.TypeId
        if kind == "Part::GeomCylinder":
            if face.Surface.Axis.cross(direction).Length > tolerance:
                return False
        elif kind == "Part::GeomPlane":
            normal = face.Surface.Axis
            across = abs(normal.dot(direction)) <= tolerance
            if not across and normal.cross(direction).Length > tolerance:
                return False
        else:
            return False
    return True


def _hole_prism(added, shape, length):
    """The hole carried on out of each mouth along its walls, or ``None``.

    What a hole cut after the blend also takes: the blend's new material
    across its mouth (a concave blend's fillet over a hole by a wall's foot).
    """
    walls, mouths = _mouths(added, shape)
    directions = [f.Surface.Axis for f in walls if f.Surface.TypeId == "Part::GeomCylinder"]
    if not directions:
        normals = [f.Surface.Axis for f in walls if f.Surface.TypeId == "Part::GeomPlane"]
        directions = [m.Surface.Axis for m in mouths if m.Surface.TypeId == "Part::GeomPlane"]
        directions += [a.cross(b) for i, a in enumerate(normals) for b in normals[i + 1:]
                       if a.cross(b).Length > 1e-6]
    pieces = []
    for direction in directions:
        direction = direction.normalize() if direction.Length > 1e-12 else direction
        if direction.Length < 0.5 or not _along(walls, direction):
            continue
        for mouth in mouths:
            point = surface._inside(mouth)
            outward = surface._normal(mouth, point).dot(direction)
            if abs(outward) > 1e-6:
                pieces.append(mouth.extrude(direction * (length if outward > 0 else -length)))
    if not pieces:
        return None
    return pieces[0].fuse(pieces[1:]) if len(pieces) > 1 else pieces[0]


def _restore(result, suppressed, shape, added, removed):
    """Put the suppressed feature back on ``result``: as if modelled after it.

    The hole is cut again, and carried on past its mouths through whatever
    the blend added there; the boss is fused back on.
    """
    if added.Volume > 1e-9:
        tool = added
        extra = result.cut(suppressed)
        if extra.Volume > 1e-9:
            reach = extra.BoundBox.DiagonalLength + added.BoundBox.DiagonalLength
            prism = _hole_prism(added, shape, reach)
            if prism is None:
                raise RuntimeError("the hole cannot be carried on through the blend")
            # Only where the part was not: there the result's material is
            # all the blend's. One tool, refined: cutting the hole and then
            # the blend's share leaves bad curves on the hole's wall.
            outside = prism.cut(suppressed)
            if outside.Volume > 1e-9:
                tool = added.fuse(outside).removeSplitter()
        result = result.cut(tool)
    if removed.Volume > 1e-9:
        result = result.fuse(removed)
    return result.copy().removeSplitter()


def _located(shape, specs, extended=True):
    found, lost = [], []
    for spec in specs:
        pieces = geometry.locate(shape, spec[0], extended=extended)
        if pieces:
            found += [(piece,) + tuple(spec[1:]) for piece in pieces]
        else:
            lost.append(spec)
    return found, lost


def _inner_solve(shape, specs):
    from freecad.blend import strategies

    result, attempts = strategies.solve(shape, specs, strategies=strategies.PLAIN)
    if result is None:
        raise RuntimeError(strategies.explain(attempts))
    return result


def suppressed_blend(shape, specs, found=None):
    """R1's work, returning ``(result, lost)``: the specs it could not restore.

    ``lost`` are blends on the feature itself (a hole's rim): gone while the
    feature is suppressed, then tried again on the restored part. Those that
    still fail come back in ``lost``.
    """
    found = found if found is not None else diagnosis.diagnose(shape, specs, failed=True)
    sets = _features(shape, found)
    if not sets:
        return None, []
    faces = [f for s in sets for f in s]
    suppressed, added, removed = _suppress(shape, faces)
    moved, lost = _located(suppressed, specs)
    if not moved:
        raise RuntimeError("no requested edge is left once the feature is suppressed")
    result = _restore(_inner_solve(suppressed, moved), suppressed, shape, added, removed)
    still = []
    if lost:
        again, missing = _located(result, lost)
        still += missing
        if again:
            try:
                result = _inner_solve(result, again)
            except RuntimeError:
                still += lost
    return result, still


def bridge_r1(shape, specs):
    """Suppress the hole or boss in the way, blend, and put it back.

    As if the blend had been modelled before the feature: the restored hole
    cuts through the blend, a restored boss stands on it.
    """
    found = diagnosis.diagnose(shape, specs, failed=True)
    if not any(d.kind == diagnosis.OBSTACLE for d in found):
        return None
    result, lost = suppressed_blend(shape, specs, found)
    if result is None:
        return None
    if lost:
        raise RuntimeError("%d blend%s on the suppressed feature itself could not be "
                           "rebuilt once it was restored" % (len(lost), "s" * (len(lost) > 1)))
    return _guard(result, shape, specs)


bridge_r1.bridge = True
bridge_r1.chamfers = True  # suppress, chamfer, restore: a chamfer's as well
bridge_r1.recipe = "R1"
bridge_r1.label = "suppressed the feature in the way, blended, and restored it"
bridge_r1.builds_laws = True  # the blend itself is the plain solver's


# --- R1 through the edge: one edge, split by a hole ----------------------------

def _on_one_curve(a, b, tolerance=1e-6):
    """Does ``b`` lie on ``a``'s curve, taken on past ``a``'s ends?"""
    curve = a.Curve
    if b.Curve.TypeId != curve.TypeId:
        return False
    try:
        return all(curve.value(curve.parameter(p)).distanceToPoint(p) < tolerance
                   for p in geometry._samples(b, 5))
    except Exception:
        return False


def _runs(specs):
    """Index lists of two or more open edges on one curve with the same radii."""
    groups = []
    for i, spec in enumerate(specs):
        if spec[0].isClosed():
            continue
        for group in groups:
            first = specs[group[0]]
            if tuple(first[1:]) == tuple(spec[1:]) and _on_one_curve(first[0], spec[0]):
                group.append(i)
                break
        else:
            groups.append([i])
    return [g for g in groups if len(g) > 1]


def _gap_vertices(pieces):
    """The facing vertex pairs between pieces in order along their curve."""
    curve = pieces[0].Curve

    def at(point):
        return curve.parameter(point)

    ordered = sorted(pieces, key=lambda e: at(e.valueAt((e.FirstParameter + e.LastParameter) / 2)))
    gaps = []
    for a, b in zip(ordered, ordered[1:], strict=False):
        va = max(a.Vertexes, key=lambda x: at(x.Point))
        vb = min(b.Vertexes, key=lambda x: at(x.Point))
        if va.Point.distanceToPoint(vb.Point) > 1e-7:
            gaps.append((va, vb))
    return gaps


def _sinks(shape, edge, face, other):
    """Does the part go on down into a depression across ``edge``: the two
    faces meet concave, or smoothly?"""
    middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
    normals = [surface._normal(face, middle), surface._normal(other, middle)]
    if normals[0].getAngle(normals[1]) < 1e-3:
        return True
    return not surface._is_convex(shape, middle, normals)


def _hole_between(shape, pieces, gap):
    """The faces of the hole between two pieces of one edge, or ``None``.

    From the walls at the gap's two vertices, across every edge where the
    part goes on down (concave or smooth), stopping at convex rims: a hole or
    pocket. If that reaches the edge's own faces it is not a hole in them.
    """
    import Part

    hosts = [f for p in pieces for f in geometry.adjacent_faces(shape, p)]
    found = []
    for vertex in gap:
        for face in shape.ancestorsOfType(vertex, Part.Face):
            if not diagnosis._contains(hosts, face) and not diagnosis._contains(found, face):
                found.append(face)
    frontier = list(found)
    while frontier:
        face = frontier.pop()
        for edge in face.Edges:
            others = [f for f in geometry.adjacent_faces(shape, edge) if not f.isSame(face)]
            if len(others) != 1 or diagnosis._contains(found, others[0]):
                continue
            if not _sinks(shape, edge, face, others[0]):
                continue
            if diagnosis._contains(hosts, others[0]):
                return None
            found.append(others[0])
            frontier.append(others[0])
    return found or None


def rejoined(shape, specs):
    """An edge a hole splits, blended whole and the hole cut again (R1).

    Each piece on its own ends at the hole's wall, and a hole narrower than
    the blend leaves the wall nothing to end on: square ends, and a ridge
    between the pieces. Blended as if before the hole, as R1 does for a hole
    in the way, the blend runs straight through and the hole cuts it. Only
    when every piece of the edge is asked for with the same radius or law;
    a law then runs over the whole edge, as it did before the hole.
    """
    runs = _runs(specs)
    if not runs:
        return None
    faces, joined = [], []
    for run in runs:
        pieces = [specs[i][0] for i in run]
        holes = []
        for gap in _gap_vertices(pieces):
            hole = _hole_between(shape, pieces, gap)
            if hole is None:
                holes = []
                break
            holes += [f for f in hole if not diagnosis._contains(holes, f)]
        if holes:
            faces += [f for f in holes if not diagnosis._contains(faces, f)]
            joined.append(run)
    if not faces:
        return None
    suppressed, added, removed = _suppress(shape, faces)
    if added.Volume < 1e-9 or removed.Volume > 1e-9:
        return None  # not only holes: a boss on the edge is #22's end walls
    whole, done = [], set()
    for run in joined:
        found = geometry.locate(suppressed, specs[run[0]][0], extended=True)
        if len(found) != 1:
            return None
        left = geometry.locate(shape, found[0])
        if len(left) != len(run) or not all(
                any(e.isSame(specs[i][0]) for i in run) for e in left):
            return None  # some of the edge was not asked for
        whole.append((found[0],) + tuple(specs[run[0]][1:]))
        done.update(run)
    moved, lost = _located(suppressed, [s for i, s in enumerate(specs) if i not in done])
    result = _restore(_inner_solve(suppressed, whole + moved), suppressed, shape, added, removed)
    if lost:
        again, missing = _located(result, lost)
        if missing or not again:
            raise RuntimeError("a blend on the hole itself could not be rebuilt")
        result = _inner_solve(result, again)
    return _guard(result, shape, specs)


rejoined.bridge = True
rejoined.chamfers = True
rejoined.recipe = "R1"
rejoined.label = "blended the edge whole through the hole that splits it, and cut the hole again"
rejoined.builds_laws = True


# --- R2: blend against the extended faces --------------------------------------

def bridge_r2(shape, specs):
    """The surface builder, run where pre-flight refused.

    Its wedge is built on the support *planes*, so it does not care where the
    faces end: whatever is in the way is trimmed by the blend. Exact for the
    blend; the neighbour changes, which the report says.
    """
    found = diagnosis.diagnose(shape, specs, failed=True)
    # Only past an obstacle: the blend then trims a hole's or boss's wall.
    # Past a cliff it would cut away (or, concave, stand proud of) whatever
    # lies beyond the face's end, which is R3's case.
    if not any(d.kind == diagnosis.OBSTACLE for d in found):
        return None
    if any(d.kind and d.kind not in (diagnosis.OBSTACLE, diagnosis.OCCT) for d in found):
        return None
    if surface.applicable(shape, specs, curved=False) is not None:
        return None
    if not _fits_without_features(shape, specs, found):
        return None
    return _guard(surface.surface_built(shape, specs), shape, specs)


def _fits_without_features(shape, specs, found):
    """Would the blend fit if the holes and bosses in its way were not there?

    Trimming an obstacle is right; a blend too big for the faces themselves
    is not made right by it.
    """
    sets = _features(shape, found)
    if not sets:
        return False
    try:
        suppressed, _added, _removed = _suppress(shape, [f for s in sets for f in s])
    except Exception as exc:
        geometry.reraise_fault(exc)
        return False
    moved, lost = _located(suppressed, specs, extended=False)
    if lost or not moved:
        return False
    return all(d.fits_as_asked for d in diagnosis.diagnose(suppressed, moved))


bridge_r2.bridge = True
bridge_r2.chamfers = True
bridge_r2.recipe = "R2"
bridge_r2.label = "blended against the extended faces, trimming what was in the way"
bridge_r2.builds_laws = True


def _concave(shape, edge):
    faces = geometry.adjacent_faces(shape, edge)
    middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
    normals = [surface._normal(face, middle) for face in faces]
    return not surface._is_convex(shape, middle, normals)


# --- R3: cliff ----------------------------------------------------------------

def _in_face(normals, convex):
    """Unit directions in each face, away from the edge, from the two normals."""
    sign = -1.0 if convex else 1.0
    n1, n2 = normals
    u1 = (n2 - n1 * n1.dot(n2)) * sign
    u2 = (n1 - n2 * n2.dot(n1)) * sign
    u1.normalize()
    u2.normalize()
    return u1, u2


def cliff_reach(radius, width, angle):
    """How far along the tangent face a cliff blend touches it (s, above)."""
    root = 2 * radius * width * math.sin(angle) - (width * math.sin(angle)) ** 2
    if root < 0:
        return None
    return width * math.cos(angle) + math.sqrt(root)


def cliff_profile(cliff_normal, width):
    """A profile tangent to one face and ending on the other's far edge.

    The arc has the radius asked for, touches the tangent face at T and passes
    through the cliff point P, ``width`` along the cliff face. With ``a`` the
    wedge angle, T is ``s = w cos a + sqrt(2 r w sin a - w^2 sin^2 a)`` along
    its face.
    """
    def profile(point, normals, radius, convex, section):
        import Part

        u = _in_face(normals, convex)
        cliff = 0 if normals[0].getAngle(cliff_normal) < 1e-6 else 1
        u_cliff, u_tangent = u[cliff], u[1 - cliff]
        angle = u_tangent.getAngle(u_cliff)
        s = cliff_reach(radius, width, angle)
        if s is None:
            raise RuntimeError("the cliff is beyond the blend's reach")
        tangent = point + u_tangent * s
        side = u_cliff - u_tangent * u_cliff.dot(u_tangent)
        side.normalize()
        centre = tangent + side * radius
        cliff_point = point + u_cliff * width
        towards = (tangent + cliff_point) * 0.5 - centre
        towards.normalize()
        middle = centre + towards * radius
        return Part.Wire([Part.LineSegment(tangent, point).toShape(),
                          Part.LineSegment(point, cliff_point).toShape(),
                          Part.Arc(cliff_point, middle, tangent).toShape()])
    return profile


def _cliff_side(item):
    """The support face the blend runs off, and its width, if constant.

    The one too narrow for the setback: the other face may end at a sharp edge
    too (a plate's far side), with room to spare.
    """
    for side in item.sides:
        if not any(k == diagnosis.CLIFF for k in side.kinds):
            continue
        widths = [w for w in side.widths if w is not None]
        if not widths or max(widths) - min(widths) > 1e-6:
            continue
        if widths[0] >= item.radius * side.setback - 1e-9:
            continue
        # The other face must hold the blend: it touches that one at s, a
        # little past the ordinary setback.
        other = next(o for o in item.sides if o is not side)
        room = [w for w in other.widths if w is not None]
        angle = math.pi - 2 * math.atan(side.setback) if side.setback else math.pi / 2
        reach = cliff_reach(item.radius, widths[0], angle)
        if reach is None or not room or reach > min(room) * (1 - 1e-6):
            continue
        return side, widths[0]
    return None, None


def bridge_r3(shape, specs):
    """Cliff-edge blends: where the ball would roll off a face, ride its edge."""
    found = diagnosis.diagnose(shape, specs, failed=True)
    if not any(d.kind == diagnosis.CLIFF for d in found):
        return None
    if surface.applicable(shape, specs, curved=False) is not None:
        return None
    result = shape
    for spec, item in zip(specs, found, strict=True):
        edges = [spec[0]] if result is shape else geometry.locate(result, spec[0])
        if len(edges) != 1:
            raise RuntimeError("an earlier blend changed an edge this one needed")
        law = surface._law(spec)
        side, width = _cliff_side(item) if item.kind == diagnosis.CLIFF else (None, None)
        if side is None:
            result = surface.blend_edge(result, edges[0], law)
            continue
        middle = diagnosis._station_point(spec[0], 0.5)
        normal = surface._normal(side.face, middle)
        result = surface.blend_edge(result, edges[0], law, cliff_profile(normal, width))
    return _guard(result, shape, specs)


bridge_r3.bridge = True
bridge_r3.recipe = "R3"
bridge_r3.label = "ran the blend over the face's far edge (a cliff edge)"
bridge_r3.builds_laws = True


# --- R3 across: roll over a narrow face onto what lies past it -----------------

def bridge_across(shape, specs):
    """Where a face beside the edge is too narrow for the blend, roll on past it.

    A 1 mm chamfer under a blend of 4, a wall's foot on treads 1 mm deep: the
    ball, held against the other face, cannot touch the narrow one, so it
    slides along the face holding it until it touches the part beyond, as a
    real ball would. That is the top past the chamfer, tangent (the result is
    the unchamfered edge's fillet), or a tread's nose, a crease. The profile
    is the part's own outline from the edge out to that contact, closed by the
    ball's arc; cut (convex) or fused (concave) along the edge.

    Kept to what can be solved in one cross-section: a straight edge between
    flat faces, one radius along it, and the same outline at both ends and
    the middle.
    """
    found = diagnosis.diagnose(shape, specs, failed=True)
    narrow = [_narrow_side(spec, item) for spec, item in zip(specs, found, strict=True)]
    if not any(side is not None for side in narrow):
        return None
    result = shape
    for spec, side in zip(specs, narrow, strict=True):
        edges = [spec[0]] if result is shape else geometry.locate(result, spec[0])
        if len(edges) != 1:
            raise RuntimeError("an earlier blend changed an edge this one needed")
        law = surface._law(spec)
        profile = None
        if side is not None:
            profile = across_profile(result, edges[0], side, geometry.largest(spec))
            if profile is None:
                return None
        result = surface.blend_edge(result, edges[0], law, profile)
    return _guard(result, shape, specs)


bridge_across.bridge = True
bridge_across.recipe = "R3"
bridge_across.label = "rolled the blend over a narrow face onto what lies past it"


def _narrow_side(spec, item):
    """The face that holds the ball, when the other beside the edge is too narrow.

    ``None`` for an edge that fits, a law, a curved edge, or no face to hold it.
    """
    if item.kind not in (diagnosis.CLIFF, diagnosis.SLIVER_CLASS) or len(item.sides) != 2:
        return None
    if geometry.is_law(spec) or len(set(geometry.radii(spec))) != 1:
        return None
    radius = geometry.largest(spec)
    short = []
    for side in item.sides:
        widths = [w for w in side.widths if w is not None]
        short.append(bool(widths) and min(widths) < radius * side.setback - 1e-9)
    if short.count(True) != 1:
        return None
    return item.sides[short.index(False)].face


def across_profile(shape, edge, holder, radius):
    """The profile rolling over the narrow face, or ``None`` if it cannot be solved.

    Solved at the edge's middle and moved along it, after checking the
    solution is the same a tenth of the way in from each end.
    """
    import Part

    if not surface.is_flat(shape, edge):
        return None
    solutions = [_roll(shape, edge, holder, radius, t) for t in (0.5, 0.1, 0.9)]
    if any(s is None for s in solutions):
        return None
    tangent, path, centre = solutions[0]
    middle = path[0]
    for other in solutions[1:]:
        shift = other[1][0] - middle
        if (len(other[1]) != len(path)
                or any((a - b - shift).Length > 1e-6 for a, b in zip(other[1], path, strict=True))
                or (other[0] - tangent - shift).Length > 1e-6):
            return None
    contact = path[-1]
    towards = (tangent + contact) * 0.5 - centre
    towards.normalize()
    bulge = centre + towards * radius

    def profile(point, _normals, _radius, _convex, _section):
        shift = point - middle
        corners = [tangent + shift] + [p + shift for p in path]
        edges = [Part.LineSegment(a, b).toShape()
                 for a, b in zip(corners[:-1], corners[1:], strict=True)]
        edges.append(Part.Arc(contact + shift, bulge + shift, tangent + shift).toShape())
        return Part.Wire(edges)
    return profile


def _roll(shape, edge, holder, radius, t):
    """Roll the ball along ``holder`` at ``t`` until it clears the part.

    Returns ``(tangent, path, centre)``: where it touches ``holder``; the
    outline from the edge's point out to where it touches beyond the narrow
    face; and its centre. ``None`` when the outline is not all straight, or
    the ball finds no place on ``holder``.
    """
    point = edge.valueAt(edge.FirstParameter + (edge.LastParameter - edge.FirstParameter) * t)
    ring = _outline(shape, edge, point)
    if ring is None:
        return None
    corners, at = ring
    count = len(corners)
    normals = [surface._normal(f, point) for f in geometry.adjacent_faces(shape, edge)]
    hold = surface._normal(holder, point)
    convex = surface._is_convex(shape, point, normals)

    def on_holder(p):
        return abs((p - point).dot(hold)) < 1e-6

    step = 1 if on_holder(corners[(at + 1) % count]) else -1
    if not on_holder(corners[(at + step) % count]):
        return None
    along = corners[(at + step) % count] - point
    width = along.Length
    along.normalize()
    side = -hold if convex else hold
    segments = [(corners[k], corners[(k + 1) % count]) for k in range(count)]

    def clear(s):
        centre = point + along * s + side * radius
        return all(_to_segment(centre, a, b)[0] >= radius - 1e-7 for a, b in segments)

    blocked, free = None, None
    for k in range(_ROLL_STEPS + 1):
        s = width * k / _ROLL_STEPS
        if clear(s):
            free = s
            break
        blocked = s
    if free is None:
        return None
    if blocked is not None:
        for _ in range(60):
            middle = (blocked + free) / 2
            blocked, free = (blocked, middle) if clear(middle) else (middle, free)
    centre = point + along * free + side * radius
    path = [point]
    k = at
    for _ in range(count):
        a, b = corners[k], corners[(k - step) % count]
        distance, nearest = _to_segment(centre, a, b)
        if distance <= radius + 1e-6 and (nearest - point).Length > 1e-9:
            path.append(nearest)
            return point + along * free, path, centre
        path.append(b)
        k = (k - step) % count
    return None


#: Steps the ball takes along the holding face before closing in by halving.
_ROLL_STEPS = 400


def _outline(shape, edge, point):
    """The part's outline square to ``edge`` through ``point``: its corners in
    order and the index of ``point``, or ``None`` if not all of it is straight."""
    direction = edge.tangentAt(edge.Curve.parameter(point))
    direction.normalize()
    for wire in shape.slice(direction, direction.dot(point)):
        if any(e.Curve.TypeId != "Part::GeomLine" for e in wire.Edges):
            continue
        corners = [v.Point for v in wire.OrderedVertexes]
        for i, corner in enumerate(corners):
            if corner.distanceToPoint(point) < 1e-6:
                return corners, i
    return None


def _to_segment(point, a, b):
    """Distance from ``point`` to the segment ``ab``, and the nearest point on it."""
    ab = b - a
    t = max(0.0, min(1.0, (point - a).dot(ab) / ab.dot(ab)))
    nearest = a + ab * t
    return (point - nearest).Length, nearest


EXACT = (bridge_r1, bridge_r2, bridge_r3, bridge_across)


# --- Suggestions: R4 full round, R5 fit radius, R1 partial ---------------------

@dataclass
class Suggestion:
    recipe: str
    text: str
    shape: object = None
    specs: list = field(default_factory=list)   # R5: the radii to use instead
    edges: list = field(default_factory=list)   # the spec indices it covers
    #: Which maker made it: what an AdvancedBlend stores to rebuild it on the
    #: next recompute (``accepted``). R5 needs none: it becomes the radii.
    key: str = ""

    def __repr__(self):
        return "<Suggestion %s: %s>" % (self.recipe, self.text)


def full_round(shape, specs, pair):
    """Replace the narrow face between ``specs[pair[0]]`` and ``specs[pair[1]]``
    with one round tangent to it and to both side walls (R4).

    The round is the circle tangent to the three faces: radius half the width
    between parallel walls square to the face, and whatever fits the three
    planes otherwise (a tapered rib, a slanted wall). The corner pieces (the
    quadrilateral from the face's edges to where the round meets the walls,
    less the circle) are cut away on a convex face, filled in on a concave
    one. The two edges must be parallel, so the section is the same all along.
    Returns ``(shape, radius)``.
    """
    import Part

    a, b = specs[pair[0]][0], specs[pair[1]][0]
    if a.Curve.TypeId != "Part::GeomLine" or b.Curve.TypeId != "Part::GeomLine":
        raise RuntimeError("a full round needs straight edges")
    direction = a.Curve.Direction
    if abs(abs(direction.dot(b.Curve.Direction)) - 1) > 1e-6:
        raise RuntimeError("the edges are not parallel")
    shared = [f for f in geometry.adjacent_faces(shape, a)
              if any(f.isSame(g) for g in geometry.adjacent_faces(shape, b))]
    if len(shared) != 1 or shared[0].Surface.TypeId != "Part::GeomPlane":
        raise RuntimeError("the edges do not bound one flat face")
    face = shared[0]
    walls = []
    for edge in (a, b):
        wall = [f for f in geometry.adjacent_faces(shape, edge) if not f.isSame(face)]
        if len(wall) != 1 or wall[0].Surface.TypeId != "Part::GeomPlane":
            raise RuntimeError("a side wall is not flat")
        walls.append(wall[0])
    middle = (a.Vertexes[0].Point + a.Vertexes[-1].Point) * 0.5
    n_face = surface._normal(face, middle)
    convex = _is_convex_face(shape, face, middle, n_face)
    sign = -1.0 if convex else 1.0  # toward the side the round's centre is on

    start = min((v.Point for v in a.Vertexes), key=lambda p: p.dot(direction))
    corner_a = start
    corner_b = b.Curve.projectPoint(start)
    planes = [(n_face * sign, corner_a)] + [
        (surface._normal(w, middle) * sign, p)
        for w, p in zip(walls, (corner_a, corner_b), strict=True)]
    centre, radius = _tangent_circle(planes, direction, start)
    feet = [centre - n * radius for n, _ in planes[1:]]  # where it meets the walls
    for wall, foot in zip(walls, feet, strict=True):
        if wall.distToShape(Part.Vertex(foot))[0] > 1e-6:
            raise RuntimeError("the round would run off a side wall")
    length = a.Length
    outline = [corner_a, corner_b, feet[1], feet[0], corner_a]
    quad = Part.Face(Part.makePolygon(outline)).extrude(direction * length)
    roll = Part.makeCylinder(radius, length, centre, direction)
    pieces = quad.cut(roll)
    result = shape.cut(pieces) if convex else shape.fuse(pieces)
    return result.removeSplitter(), radius


def _tangent_circle(planes, direction, origin):
    """The circle in the section through ``origin`` square to ``direction``
    that is at the same distance from three planes, on their normals' side.

    Each plane is ``(n, point)``: n . (c - point) = r. With
    ``direction . c = direction . origin`` that is four linear equations.
    """
    import numpy

    rows, rhs = [], []
    for n, point in planes:
        rows.append([n.x, n.y, n.z, -1.0])
        rhs.append(n.dot(point))
    rows.append([direction.x, direction.y, direction.z, 0.0])
    rhs.append(direction.dot(origin))
    try:
        x, y, z, radius = numpy.linalg.solve(numpy.array(rows), numpy.array(rhs))
    except numpy.linalg.LinAlgError:
        raise RuntimeError("no round is tangent to the three faces") from None
    if radius <= 1e-9:
        raise RuntimeError("no round is tangent to the three faces")
    import FreeCAD
    return FreeCAD.Vector(x, y, z), float(radius)


def _is_convex_face(shape, face, point, normal):
    """Is the narrow face the top of a rib (material below) rather than a slot floor?

    Seen from just above the face's middle, beside a wall: outside means a rib.
    """
    return not shape.isInside(point + normal * 1e-3, 1e-7, True)


def _pairs(found, specs):
    pairs = []
    for i, item in enumerate(found):
        if item.kind != diagnosis.OVERLAP or item.blocker is None:
            continue
        for j, spec in enumerate(specs):
            if j != i and spec[0].isSame(item.blocker):
                pair = tuple(sorted((i, j)))
                if pair not in pairs:
                    pairs.append(pair)
    return pairs


def _rest(specs, covered):
    return [spec for k, spec in enumerate(specs) if k not in covered]


def _valid(result, source, specs):
    from freecad.blend import validate

    if result is None:
        return False
    return bool(validate.validate(result, source=source, specs=specs))


def suggest_full_round(shape, specs, found):
    out = []
    pairs = _pairs(found, specs)
    if not pairs:
        return out
    result = shape
    covered = []
    radii = []
    for pair in pairs:
        if any(k in covered for k in pair):
            continue
        located = [geometry.locate(result, specs[k][0]) for k in pair]
        if any(len(edges) != 1 for edges in located):
            continue
        current = [(located[0][0],) + tuple(specs[pair[0]][1:]),
                   (located[1][0],) + tuple(specs[pair[1]][1:])]
        narrow = [f for f in geometry.adjacent_faces(result, current[0][0])
                  if any(f.isSame(g) for g in geometry.adjacent_faces(result, current[1][0]))]
        try:
            result, radius = full_round(result, current, (0, 1))
        except Exception as exc:
            geometry.reraise_fault(exc)
            continue
        covered += list(pair)
        # The narrow face's other edges (a rib's ends) went with it: the
        # round's own ends replace them.
        if narrow:
            covered += [k for k, spec in enumerate(specs) if k not in covered
                        and any(spec[0].isSame(e) for e in narrow[0].Edges)]
        radii.append(radius)
    if not covered:
        return out
    rest = _rest(specs, covered)
    if rest:
        moved, lost = _located(result, rest)
        if lost:
            return out
        try:
            result = _inner_solve(result, moved)
        except RuntimeError:
            return out
    check = [spec for k, spec in enumerate(specs) if k in covered] + rest
    if _valid(result, shape, check):
        text = "Full round across the narrow face%s (radius %s) in place of %d blends" % (
            "s" * (len(radii) > 1), ", ".join("%.3g" % r for r in radii), len(covered))
        out.append(Suggestion("R4", text, shape=result, edges=sorted(covered),
                              key="full-round"))
    return out


def _sliver_faces(shape, found):
    """The sliver faces the diagnosis found, each once."""
    slivers = []
    for item in found:
        if item.kind != diagnosis.SLIVER_CLASS or item.where is None:
            continue
        index = item.stations.index(item.where)
        for side in item.sides:
            if not side.face.isSame(item.face):
                continue
            width = side.widths[index]
            if width is not None and width < item.radius * diagnosis.SLIVER:
                face = side.face
            else:
                across = [f for f in geometry.adjacent_faces(shape, item.blocker)
                          if not f.isSame(item.face)]
                face = across[0] if across else None
            if face is not None and not any(face.isSame(f) for f in slivers):
                slivers.append(face)
    return slivers


def suggest_without_sliver(shape, specs, found):
    """Remove a sliver face (a step far smaller than the radius), then blend.

    The sliver goes with one of its neighbours, so the faces either side of it
    close up: a 0.05 mm step becomes one flat top. It changes the part by the
    sliver's size, so it is offered, never built on its own.
    """
    out = []
    for sliver in _sliver_faces(shape, found):
        size = min(e.Length for e in sliver.Edges)
        best = None
        for edge in sliver.Edges:
            if edge.Length < size * 2:
                continue  # across the sliver, not along it
            for other in geometry.adjacent_faces(shape, edge):
                if other.isSame(sliver):
                    continue
                try:
                    suppressed, _added, _removed = _suppress(shape, [sliver, other])
                except Exception as exc:
                    geometry.reraise_fault(exc)
                    continue
                moved, lost = _located(suppressed, specs)
                if not moved:
                    continue
                carried, origins, lost = _carry_over(suppressed, moved, lost, size * 2 + 1e-6)
                built = None
                for attempt in ([*moved, *carried], moved) if carried else (moved,):
                    try:
                        result = _inner_solve(suppressed, attempt)
                    except RuntimeError:
                        continue
                    if _valid(result, shape, attempt):
                        built = (result, attempt)
                        break
                if built is None:
                    continue
                result, attempt = built
                if len(attempt) == len(moved):
                    lost = lost + origins  # carried over, but that did not build
                    carried = []
                if best is None or len(lost) < len(best[1]):
                    best = (result, lost, attempt, len(carried))
        if best is not None:
            result, lost, moved, carried = best
            notes = []
            if carried:
                notes.append("%d blend%s moved with the face" % (carried, "s" * (carried > 1)))
            if lost:
                notes.append("%d blend%s on it left out" % (len(lost), "s" * (len(lost) > 1)))
            note = "".join("; " + n for n in notes)
            out.append(Suggestion("R1", "Remove the %.3g mm sliver, then blend%s" % (size, note),
                                  shape=result, specs=moved, key="sliver",
                                  edges=[i for i, spec in enumerate(specs)
                                         if not any(spec is x for x in lost)]))
            break
    return out


def _carry_over(shape, moved, lost, reach):
    """Blends whose edge moved when the sliver closed up: put each on the edge
    now lying alongside where it was (within ``reach``, parallel, overlapping).

    Returns ``(new_specs, their_old_specs, still_lost)``. An edge already blended (it ran on into a
    neighbour's) counts as carried with nothing to add; an edge of the sliver
    itself has nowhere to go, and stays lost.
    """
    pairs, still = [], []
    for spec in lost:
        edge = spec[0]
        if edge.Curve.TypeId != "Part::GeomLine":
            still.append(spec)
            continue
        direction = edge.Curve.Direction
        middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
        import Part

        probe = Part.Vertex(middle)
        target = None
        for candidate in shape.Edges:
            if candidate.Curve.TypeId != "Part::GeomLine":
                continue
            if abs(abs(candidate.Curve.Direction.dot(direction)) - 1) > 1e-9:
                continue
            if candidate.distToShape(probe)[0] <= reach:
                target = candidate
                break
        if target is None:
            still.append(spec)
        elif any(target.isSame(m[0]) for m in moved) or \
                any(target.isSame(p[1][0]) for p in pairs):
            continue  # already blended
        else:
            pairs.append((spec, (target, *spec[1:])))
    return [new for _old, new in pairs], [old for old, _new in pairs], still


def _fitted(spec, item):
    """The spec, shrunk to fit: a law where the room varies along the edge."""
    if item.fit is None or item.fits_as_asked:
        return spec
    if geometry.is_chamfer(spec):
        return _fitted_chamfer(spec, item)
    stations = [(t, f) for t, f in zip(item.stations, item.fits, strict=True)
                if f is not None]
    need = [diagnosis._radius_at(spec, t) for t, _ in stations]
    sizes = [min(n, f * FIT_MARGIN) for n, (_t, f) in zip(need, stations, strict=True)]
    if max(sizes) - min(sizes) < 1e-9:
        return (spec[0], sizes[0])
    section = spec[1].section if geometry.is_law(spec) else geometry.CIRCULAR
    points = [(0.0, sizes[0])] + [(t, s) for (t, _f), s in zip(stations, sizes, strict=True)]
    points.append((1.0, sizes[-1]))
    return (spec[0], geometry.Law(points, section))


def _fitted_chamfer(spec, item):
    """A chamfer shrunk to fit, both distances together (an angle stays an
    angle): constant where the room is, else its first distance eased down
    where it is tight, through the stations."""
    chamfer = spec[1]
    factors = []
    for t, fit in zip(item.stations, item.fits, strict=True):
        if fit is None:
            continue
        need = diagnosis._radius_at(spec, t)
        factors.append((t, min(1.0, fit * FIT_MARGIN / need) if need > 0 else 1.0))
    if not factors:
        return spec
    if max(f for _, f in factors) - min(f for _, f in factors) < 1e-9:
        return (spec[0], _scaled_chamfer(chamfer, factors[0][1]))
    points = [(t, chamfer.at(t)[0] * f) for t, f in factors]
    points = [(0.0, points[0][1])] + points + [(1.0, points[-1][1])]
    return (spec[0], geometry.Chamfer(chamfer.distance, chamfer.other, chamfer.first,
                                      geometry.Law(points)))


def _scaled_chamfer(chamfer, factor):
    law = None if chamfer.law is None else geometry.Law(
        [(t, d * factor) for t, d in chamfer.law.points])
    return geometry.Chamfer(chamfer.distance * factor, chamfer.other * factor,
                            chamfer.first, law)


def _plain(spec, original):
    """A fitted law's constant counterpart, the smallest it takes: what OCCT
    can build alongside any neighbours."""
    if geometry.is_chamfer(spec):
        if spec[1].law is None or original[1].law is not None:
            return spec
        low = spec[1].law.smallest / spec[1].distance
        return (spec[0], _scaled_chamfer(geometry.Chamfer(
            spec[1].distance, spec[1].other, spec[1].first), low))
    if geometry.is_law(spec) and not geometry.is_law(original):
        return (spec[0], geometry.smallest(spec))
    return spec


def suggest_fit(shape, specs, found, names=None):
    """R5: the radius asked for wherever it fits, eased down where it does not."""
    from freecad.blend import strategies

    out = []
    fitted = [_fitted(spec, item) for spec, item in zip(specs, found, strict=True)]
    if all(a is b for a, b in zip(fitted, specs, strict=True)):
        return _suggest_scaled(shape, specs)
    candidates = [fitted]
    # The laws need the surface builder; offer a plain radius too, the
    # smallest each edge needs, which OCCT can build with any neighbours.
    plain = [_plain(spec, original) for spec, original in zip(fitted, specs, strict=True)]
    if any(a is not b for a, b in zip(plain, fitted, strict=True)):
        candidates.append(plain)
    for candidate in candidates:
        result, attempts = strategies.solve(shape, candidate, strategies=strategies.PLAIN)
        if result is not None:
            changed = [i for i, (a, b) in enumerate(zip(candidate, specs, strict=True))
                       if a is not b]
            out.append(Suggestion("R5", _describe_fit(candidate, specs, changed, names),
                                  shape=result, specs=candidate, edges=changed, key="fit"))
            break
    if not out:
        out += _suggest_scaled(shape, specs)
    return out


def _describe_fit(candidate, specs, changed, names=None):
    size = "distance" if any(geometry.is_chamfer(s) for s in specs) else "radius"
    parts = []
    for i in changed:
        spec = candidate[i]
        label = names[i] if names else "edge %d" % (i + 1)
        if geometry.is_law(spec) or (geometry.is_chamfer(spec) and spec[1].law
                                     and not specs[i][1].law):
            low = spec[1].law.smallest if geometry.is_chamfer(spec) else geometry.smallest(spec)
            high = specs[i][1].distance if geometry.is_chamfer(spec) else geometry.largest(specs[i])
            parts.append("%s eased from %.3g to %.3g where it is tight" % (label, high, low))
        elif geometry.is_chamfer(spec) and not spec[1].equal:
            parts.append("%s at %.3g x %.3g" % (label, spec[1].distance, spec[1].other))
        elif geometry.is_chamfer(spec):
            parts.append("%s at %.3g" % (label, spec[1].distance))
        else:
            parts.append("%s at %.3g" % (label, geometry.largest(spec)))
    if len(parts) > 3:
        return "Fit the %s to the room there is on %d edges" % (size, len(parts))
    return "Fit the %s to the room there is: %s" % (size, "; ".join(parts))


def _scaled(specs, factor):
    out = []
    for spec in specs:
        if geometry.is_chamfer(spec):
            out.append((spec[0], _scaled_chamfer(spec[1], factor)))
        elif geometry.is_law(spec):
            law = spec[1]
            out.append((spec[0], geometry.Law([(t, r * factor) for t, r in law.points],
                                              law.section)))
        else:
            out.append((spec[0],) + tuple(r * factor for r in spec[1:]))
    return out


def _suggest_scaled(shape, specs, steps=(0.9, 0.75, 0.5, 0.25)):
    """R5 where room cannot be measured: the largest scale of every radius that
    builds, found by trying a few and narrowing between the last two."""
    from freecad.blend import strategies

    def builds(factor):
        result, _ = strategies.solve(shape, _scaled(specs, factor),
                                     strategies=strategies.PLAIN)
        return result

    low, high, best = None, 1.0, None
    for factor in steps:
        result = builds(factor)
        if result is not None:
            low, best = factor, result
            break
        high = factor
    if low is None:
        return []
    for _ in range(3):
        middle = (low + high) / 2
        result = builds(middle)
        if result is not None:
            low, best = middle, result
        else:
            high = middle
    scaled = _scaled(specs, low)
    size = "distance" if any(geometry.is_chamfer(s) for s in specs) else "radius"
    return [Suggestion("R5", "Every %s at %.0f%% of what was asked (largest %.3g)"
                       % (size, low * 100, max(geometry.largest(s) for s in scaled)),
                       shape=best, specs=scaled, edges=list(range(len(specs))), key="fit")]


def suggest_partial(shape, specs, found):
    """R1 without the blends on the feature itself, when only those fail."""
    try:
        result, lost = suppressed_blend(shape, specs, found)
    except Exception as exc:
        geometry.reraise_fault(exc)
        return []
    if result is None or not lost:
        return []
    kept = [s for s in specs if not any(s is lost_spec for lost_spec in lost)]
    if not _valid(result, shape, kept):
        return []
    try:
        _guard(result, shape, specs)
    except Unchanged:
        return []
    covered = [i for i, s in enumerate(specs) if any(s is x for x in kept)]
    return [Suggestion("R1", "Suppress the feature in the way, blend, restore it; "
                             "%d blend%s on the feature itself left out"
                             % (len(lost), "s" * (len(lost) > 1)),
                       shape=result, specs=kept, edges=covered, key="partial")]


# --- A chamfer's full round: the flat across the narrow face ------------------

def _narrow_room(shape, spec, item):
    """``(face index, room)`` where ``spec``'s chamfer runs off a face at a
    sharp edge or across a sliver, and the room there is the same all along
    (the far edge parallel); else ``None``."""
    if item.kind not in (diagnosis.CLIFF, diagnosis.SLIVER_CLASS, diagnosis.OVERLAP):
        return None
    faces = geometry.adjacent_faces(shape, spec[0])
    for side in item.sides:
        if not side.face.isSame(item.face):
            continue
        widths = [w for w in side.widths if w is not None]
        if not widths or max(widths) - min(widths) > 1e-6:
            return None
        index = 0 if side.face.isSame(faces[0]) else 1
        return index, min(widths)
    return None


def suggest_flat_across(shape, specs, found):
    """R4 for chamfers: a chamfer too wide for a narrow face takes the flat
    right across it, its distance on the wall kept: to the face's far edge,
    or, where a chamfer comes from that edge too, to the middle, the two
    meeting in a ridge. Constant chamfers on straight or round edges whose
    narrow face is the same width all along."""
    if not specs or not all(geometry.is_chamfer(s) for s in specs):
        return []
    changed, new = [], list(specs)
    for i, (spec, item) in enumerate(zip(specs, found, strict=True)):
        if spec[1].law is not None or item.fits_as_asked:
            continue
        narrow = _narrow_room(shape, spec, item)
        if narrow is None:
            continue
        index, room = narrow
        if item.kind == diagnosis.OVERLAP:
            if not any(s[0].isSame(item.blocker) for s in specs):
                continue
            room /= 2.0  # each to the middle: a ridge
        faces = geometry.adjacent_faces(shape, spec[0])
        d1, d2 = geometry.chamfer_faces(shape, spec[0], spec[1])
        keep = (d2, d1)[index]  # on the other face, the wall
        wall = faces[1 - index]
        new[i] = (spec[0], geometry.Chamfer(keep, room,
                                            geometry.first_point(shape, spec[0], wall)))
        changed.append(i)
    if not changed:
        return []
    together = all(surface.is_flat(shape, s[0]) for s in new)
    try:
        result = surface.build_chamfers(shape, new, together=together)
    except Exception as exc:
        geometry.reraise_fault(exc)
        return []
    if not _valid(result, shape, new):
        return []
    if any(found[i].kind == diagnosis.OVERLAP for i in changed):
        text = "Meet the chamfers in a ridge across the narrow face"
    elif len(changed) > 1:
        text = ("Take %d chamfers right across their narrow faces, their distance on "
                "the wall kept" % len(changed))
    else:
        text = "Take the chamfer right across the narrow face, its distance on the wall kept"
    return [Suggestion("R4", text, shape=result, specs=new, edges=changed,
                       key="flat-across")]


MAKERS = {
    "partial": lambda shape, specs, found: suggest_partial(shape, specs, found),
    "sliver": lambda shape, specs, found: suggest_without_sliver(shape, specs, found),
    "full-round": lambda shape, specs, found: suggest_full_round(shape, specs, found),
    "flat-across": lambda shape, specs, found: suggest_flat_across(shape, specs, found),
}


def accepted(shape, specs, key):
    """Rebuild a suggestion the person accepted, on the shape as it is now.

    Returns the :class:`Suggestion`, or ``None`` if that recipe no longer
    produces a valid result (the part changed under it).
    """
    maker = MAKERS.get(key)
    if maker is None:
        raise ValueError("unknown bridge %r" % key)
    found = diagnosis.diagnose(shape, specs, failed=True)
    for suggestion in maker(shape, specs, found):
        if suggestion.key == key:
            return suggestion
    return None


def bridge_shape(result, source):
    """What a bridge changed: the material added and removed, for a preview."""
    import Part

    pieces = []
    for piece in (result.cut(source), source.cut(result)):
        pieces += [s for s in piece.Solids if s.Volume > 1e-9]
    return Part.makeCompound(pieces) if pieces else Part.Shape()


def suggest(shape, specs, found=None, names=None):
    """Validated approximations to offer when nothing exact could be built.

    Never applied by the solver: each changes what was asked, so the person
    chooses. Ordered nearest to the request first.
    """
    found = found if found is not None else diagnosis.diagnose(shape, specs, failed=True)
    out = []
    rounds = suggest_flat_across if any(geometry.is_chamfer(s) for s in specs) \
        else suggest_full_round
    for maker in (suggest_partial, suggest_without_sliver, rounds, suggest_fit):
        try:
            if maker is suggest_fit:
                out += maker(shape, specs, found, names)
            else:
                out += maker(shape, specs, found)
        except Exception as exc:
            geometry.reraise_fault(exc)
            continue
    return out

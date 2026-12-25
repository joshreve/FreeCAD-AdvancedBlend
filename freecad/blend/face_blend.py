# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Face-to-face blends: a rolling ball between two faces that share no edge.

``Part::Fillet`` takes edges only. Asked for two faces instead, the ball
rolls on both, and whatever lies between them is taken off (the ball inside
the material: a convex blend, which removes a chamfer, a narrow land or a
step between the faces) or filled (the ball outside it: a concave blend,
which fills an inside chamfer or a gap at an inside corner).

The blend is the edge blend the two faces' surfaces would have had where
they meet (the *apex*, not an edge of the part), in three families where
that is exact:

- **Flat**: two planes. The ball's centre runs along a line; the section
  (``surface._profile``: round or G2, constant or a law along the line) is
  lofted along the planes' meeting line.
- **Extruded**: planes and cylinders all running one way (a chamfered seam
  on a D, a pad's outline). Every cross-section is the same: the rolling
  ball between a line and a circle, or two circles (``surface.rolled``), its
  sides arcs on the cylinders; constant and round only.
- **Revolved**: a plane square to an axis and cylinders or cones on it (a
  chamfered boss's or hole's rim, a boss's root). In a half-plane through
  the axis both faces are straight, so the flat section, turned all the way
  round, is exact: round or G2, constant.

The corner between the apex and the ball's two tangent lines is made whole
first (filled, convex; emptied, concave), then the wedge (that corner less
the ball's side of its arc) is cut out or fused on: whatever lay between the
faces goes, and a ball whose arc lies outside the part is still built.

Anything else is refused with the reason.
"""
import math

from freecad.blend import geometry

#: A varying size is lofted through this many cross-sections.
STATIONS = 19

#: How closely the two tangent lines' ends must agree along the blend (mm).
ENDS = 1e-6

#: Angles at which a revolved blend's tangent circles are checked to lie on
#: their faces.
ROUND = 12

#: How nearly parallel two axes or directions must be.
PARALLEL = 1e-9


class NotBuildable(Exception):
    """These two faces cannot be blended face to face (yet)."""


class Pair:
    """A planned blend along a line: the apex from ``start`` to ``end``, the
    faces' normals there, convex or not, the size (a number or a
    ``geometry.Law`` along the line), and the section maker
    ``maker(point, normals, radius, convex, section)``."""

    def __init__(self, start, end, normals, convex, size, maker=None):
        self.start = start
        self.end = end
        self.normals = normals
        self.convex = convex
        self.size = size
        self.maker = maker or _section

    def law(self):
        return _law(self.size)


class Revolved:
    """A planned blend turned all the way round ``axis`` (point, direction):
    its section at ``apex`` in one half-plane through the axis."""

    def __init__(self, apex, normals, convex, size, axis):
        self.apex = apex
        self.normals = normals
        self.convex = convex
        self.size = size
        self.axis = axis

    def law(self):
        return _law(self.size)


def _law(size):
    if isinstance(size, geometry.Law):
        return size
    return geometry.Law([(0.0, float(size))])


def _normal(face):
    u0, u1, v0, v1 = face.ParameterRange
    n = face.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
    n.normalize()
    return n


def _normal_at(face, point):
    """``face``'s outward normal where its surface (carried on past the face
    if need be) passes ``point``."""
    u, v = face.Surface.parameter(point)
    n = face.normalAt(u, v)
    n.normalize()
    return n


def _shared(a, b):
    """The edges ``a`` and ``b`` share."""
    return [e for e in a.Edges if any(e.isSame(f) for f in b.Edges)]


def _on_shared(point, shared):
    """True when ``point`` lies on one of the shared edges' curves: that
    corner is an edge of the part, to be blended as an edge."""
    import Part

    return any(Part.Vertex(point).distToShape(e.Curve.toShape())[0] < 1e-6 for e in shared)


def plan(shape, faces, size):
    """The blend between ``faces`` (two faces of ``shape``) at ``size``;
    raises :class:`NotBuildable` saying why not."""
    if len(faces) != 2:
        raise NotBuildable("a face-to-face blend takes two faces")
    one, other = faces
    if one.isSame(other):
        raise NotBuildable("the two faces are the same face")
    shared = _shared(one, other)
    kinds = {f.Surface.TypeId for f in faces}
    if kinds == {"Part::GeomPlane"}:
        if shared:  # two planes meet along one line only
            raise NotBuildable("the faces share an edge: blend that edge instead")
        return _flat(shape, faces, size)
    if not kinds <= {"Part::GeomPlane", "Part::GeomCylinder", "Part::GeomCone"}:
        raise NotBuildable("only flat, cylindrical and conical faces are blended face "
                           "to face yet")
    axis = _common_axis(faces)
    if axis is not None:
        return _revolved(shape, faces, size, axis, shared)
    direction = _common_direction(faces)
    if direction is not None:
        return _extruded(shape, faces, size, direction, shared)
    raise NotBuildable("the faces neither share an axis nor run the same way, so the "
                       "ball's section changes along the blend; not built yet")


# -- flat ----------------------------------------------------------------------

def _flat(shape, faces, size):
    one, other = faces
    n1, n2 = _normal(one), _normal(other)
    angle = n1.getAngle(n2)
    if angle < 1e-6 or angle > math.pi - 1e-6:
        raise NotBuildable("the faces are parallel: no one ball touches both along a line")
    c1, c2 = one.CenterOfMass, other.CenterOfMass
    behind = (n1.dot(c2 - c1) < 0, n2.dot(c1 - c2) < 0)
    if behind == (True, True):
        convex = True
    elif behind == (False, False):
        convex = False
    else:
        raise NotBuildable("the faces face neither away from each other nor towards it")
    d = n1.cross(n2)
    d.normalize()
    # The point on both planes nearest the first face's centre.
    p1 = one.Surface.Position
    p2 = other.Surface.Position
    h1, h2 = n1.dot(p1), n2.dot(p2)
    k = n1.dot(n2)
    a = (h1 - h2 * k) / (1 - k * k)
    b = (h2 - h1 * k) / (1 - k * k)
    base = n1 * a + n2 * b
    base = base + d * d.dot(c1 - base)
    return _along_line(shape, faces, size, base, d, (n1, n2), convex, _section)


def _along_line(shape, faces, size, base, d, normals, convex, maker):
    """The stretch of the apex line through ``base`` (direction ``d``) where
    both of the ball's tangent lines lie on their faces."""
    law = _law(size)
    reach = 4 * shape.BoundBox.DiagonalLength
    spans = []
    for t in (0.0,) if _constant(law) else (0.0, 0.5, 1.0):
        wire = maker(base, list(normals), law.at(t), convex, law.section)
        for face, touch in zip(faces, _touches(wire, base), strict=True):
            spans.append(_along(face, touch, d, base, reach))
    first = max(s[0] for s in spans)
    last = min(s[1] for s in spans)
    if any(abs(s[0] - first) > ENDS or abs(s[1] - last) > ENDS for s in spans):
        raise NotBuildable("the ball's tangent lines run off their faces at different "
                           "places along the blend")
    if last - first < 1e-6:
        raise NotBuildable("the ball's tangent lines do not lie on their faces")
    return Pair(base + d * first, base + d * last, normals, convex, size, maker)


def _constant(law):
    return all(abs(r - law.points[0][1]) < 1e-12 for _, r in law.points)


def _section(point, normals, radius, convex, section):
    from freecad.blend import surface

    return surface._profile(point, list(normals), radius, convex, section)


def _touches(wire, point):
    """The section's two tangent points: its two sides' far ends, on the
    first face and then the second."""
    ends = []
    for side in wire.Edges[:2]:
        far = max((v.Point for v in side.Vertexes), key=lambda p: p.distanceToPoint(point))
        if far.distanceToPoint(point) < 1e-9:
            raise NotBuildable("the blend's section is degenerate")
        ends.append(far)
    return tuple(ends)


def _along(face, touch, d, base, reach):
    """Where the tangent line through ``touch`` lies on ``face``: its first
    and last distance along ``d`` from ``base``, as one stretch."""
    import Part

    line = Part.LineSegment(touch - d * reach, touch + d * reach).toShape()
    common = line.common(face)
    edges = common.Edges
    if not edges:
        raise NotBuildable("the ball does not reach one of the faces at this size")
    if len(edges) != 1:
        raise NotBuildable("the ball's tangent line crosses a hole or a notch in a face")
    ends = sorted(d.dot(v.Point - base) for v in edges[0].Vertexes)
    return ends[0], ends[-1]


# -- extruded ------------------------------------------------------------------

def _common_direction(faces):
    """The way every cylinder's axis runs, every plane lying along it: or
    ``None``."""
    axes = [f.Surface.Axis for f in faces if f.Surface.TypeId == "Part::GeomCylinder"]
    if not axes or any(f.Surface.TypeId == "Part::GeomCone" for f in faces):
        return None
    d = axes[0] * (1 / axes[0].Length)
    if any(abs(abs(a.dot(d)) / a.Length - 1) > PARALLEL for a in axes):
        return None
    for f in faces:
        if f.Surface.TypeId == "Part::GeomPlane" and abs(_normal(f).dot(d)) > PARALLEL:
            return None
    return d


def _traces(faces, point, d):
    """Each face's trace in the cross-section through ``point`` square to
    ``d``: ``("line", point on it, direction)`` or ``("circle", centre, r)``."""
    found = []
    for f in faces:
        s = f.Surface
        if s.TypeId == "Part::GeomPlane":
            n = _normal(f)
            on = point - n * n.dot(point - s.Position)
            found.append(("line", on, d.cross(n)))
        else:
            centre = s.Center + d * d.dot(point - s.Center)
            found.append(("circle", centre, s.Radius))
    return found


def _extruded(shape, faces, size, d, shared=()):
    """Planes and cylinders running one way: the apex is where their traces
    meet in a cross-section, and not on an edge they share (a D's flat and
    its cylinder meet at both seams): the meeting nearest both faces."""
    from freecad.blend import surface

    law = _law(size)
    if not _constant(law) or law.section != geometry.CIRCULAR:
        raise NotBuildable("a blend between curved faces running one way is built "
                           "constant and round only")
    import Part

    meets = _meet(_traces(faces, faces[0].CenterOfMass, d), d)
    if not meets:
        raise NotBuildable("the faces' surfaces do not meet, so there is no corner "
                           "between them to round")
    meets = [p for p in meets if not _on_shared(p, shared)]
    if not meets:
        raise NotBuildable("the faces share an edge where they meet: blend that edge "
                           "instead")
    apex = min(meets, key=lambda p: sum(f.distToShape(Part.Vertex(p))[0] for f in faces))
    normals = tuple(_normal_at(f, apex) for f in faces)
    convex = _convex_at(shape, apex)
    maker = surface.rolled(list(faces))
    try:
        return _along_line(shape, faces, size, apex, d, normals, convex, maker)
    except RuntimeError as exc:  # the ball does not fit between the traces
        raise NotBuildable(str(exc)) from exc


def _meet(traces, d):
    """Where two traces (lines and circles in one cross-section) meet."""
    (k1, a1, b1), (k2, a2, b2) = traces
    if k1 == "circle" and k2 == "line":
        (k1, a1, b1), (k2, a2, b2) = (k2, a2, b2), (k1, a1, b1)
    if k1 == "line" and k2 == "line":
        n = b1.cross(b2)
        if n.Length < 1e-12:
            return []
        s = (a2 - a1).cross(b2).dot(n) / n.dot(n)
        return [a1 + b1 * s]
    if k1 == "line":
        u = b1 * (1 / b1.Length)
        f = a1 - a2
        b = f.dot(u)
        disc = b * b - (f.dot(f) - b2 * b2)
        if disc < 0:
            return []
        root = math.sqrt(disc)
        return [a1 + u * (-b + root), a1 + u * (-b - root)]
    gap = a2 - a1
    dist = gap.Length
    if dist < 1e-12 or dist > b1 + b2 or dist < abs(b1 - b2):
        return []
    a = (b1 * b1 - b2 * b2 + dist * dist) / (2 * dist)
    h = math.sqrt(max(b1 * b1 - a * a, 0.0))
    axis = gap * (1 / dist)
    base = a1 + axis * a
    across = d.cross(axis)
    return [base + across * h, base - across * h]


def _convex_at(shape, apex):
    """Convex when the apex, the corner the faces would have made, is out
    in the air (the faces turn away from each other round it)."""
    if shape.isInside(apex, 1e-7, True) and not shape.isInside(apex, 1e-7, False):
        raise NotBuildable("the corner the faces would make lies on the part's surface")
    return not shape.isInside(apex, 1e-7, False)


# -- revolved ------------------------------------------------------------------

def _axis_of(face):
    s = face.Surface
    if s.TypeId == "Part::GeomCylinder":
        return s.Center, s.Axis * (1 / s.Axis.Length)
    if s.TypeId == "Part::GeomCone":
        return s.Apex, s.Axis * (1 / s.Axis.Length)
    return None


def _common_axis(faces):
    """The axis every cylinder and cone turns about, every plane square to
    it: ``(point, direction)``, or ``None``."""
    axes = [a for a in (_axis_of(f) for f in faces) if a is not None]
    if not axes:
        return None
    point, d = axes[0]
    for p, a in axes[1:]:
        if abs(abs(a.dot(d)) - 1) > PARALLEL:
            return None
        off = p - point
        if (off - d * off.dot(d)).Length > 1e-7:
            return None
    for f in faces:
        if f.Surface.TypeId == "Part::GeomPlane" and \
                abs(abs(_normal(f).dot(d)) - 1) > PARALLEL:
            return None
    return point, d


def _revolved(shape, faces, size, axis, shared=()):
    """Turned about a shared axis: in the half-plane through the axis and
    the first face's middle, both traces are straight; their crossing is
    the apex, and the flat section there is turned all the way round."""
    import FreeCAD

    point, d = axis
    law = _law(size)
    if not _constant(law):
        raise NotBuildable("a blend turned about an axis is built at one size all the "
                           "way round, not under a law")
    out = None
    for f in faces:
        off = f.CenterOfMass - point
        off = off - d * off.dot(d)
        if off.Length > 1e-9:
            out = off * (1 / off.Length)
            break
    if out is None:
        out = d.cross(FreeCAD.Vector(1, 0, 0))
        if out.Length < 1e-6:
            out = d.cross(FreeCAD.Vector(0, 1, 0))
        out.normalize()
    lines = []
    for f in faces:
        s = f.Surface
        if s.TypeId == "Part::GeomPlane":
            lines.append((point + d * d.dot(s.Position - point), out))
        elif s.TypeId == "Part::GeomCylinder":
            lines.append((point + out * s.Radius, d))
        else:  # a cone: its line from the apex through its reference circle
            rim = s.Center + out * s.Radius
            run = rim - s.Apex
            lines.append((s.Apex, run * (1 / run.Length)))
    (p1, u1), (p2, u2) = lines
    n = u1.cross(u2)
    if n.Length < 1e-9:
        raise NotBuildable("the faces are parallel in every section through the axis: "
                           "no one ball touches both")
    apex = p1 + u1 * ((p2 - p1).cross(u2).dot(n) / n.dot(n))
    if d.cross(apex - point).Length < 1e-9:
        raise NotBuildable("the corner the faces would make is on the axis")
    if _on_shared(apex, shared):
        raise NotBuildable("the faces share an edge: blend that edge instead")
    normals = tuple(_normal_at(f, apex) for f in faces)
    convex = _convex_at(shape, apex)
    wire = _section(apex, normals, law.points[0][1], convex, law.section)
    for v in wire.Vertexes:
        q = v.Point - point
        if (q - d * q.dot(d)).dot(out) < 1e-9:
            raise NotBuildable("the ball's section reaches the axis")
    for face, touch in zip(faces, _touches(wire, apex), strict=True):
        for k in range(ROUND):
            turned = FreeCAD.Rotation(d, 360.0 * k / ROUND).multVec(touch - point) + point
            if not face.isInside(turned, 1e-6, True):
                raise NotBuildable("the ball's tangent circle runs off one of the faces")
    return Revolved(apex, normals, convex, size, (point, d))


# -- build ---------------------------------------------------------------------

def build(shape, pair):
    """The part with the blend: its corner made whole, then its wedge cut
    out (convex) or fused on (concave)."""
    if isinstance(pair, Revolved):
        wedge, corner = _revolved_solids(pair)
    else:
        wedge, corner = _lofted_solids(pair)
    for solid in (wedge, corner):
        if not solid.isValid() or solid.Volume <= 0:
            raise RuntimeError("the blend's wedge did not form a solid")
    # Whatever lies between the faces goes, and the ball's section is all
    # that is left there: the corner between the apex and the tangent lines
    # is first made whole (convex: filled; concave: emptied), then the wedge
    # taken off it or put in. A plain cut alone would miss where the ball's
    # arc lies outside the part (a 1 mm chamfer under an r 1 round).
    made = shape.fuse(corner).cut(wedge) if pair.convex else shape.cut(corner).fuse(wedge)
    result = made.removeSplitter()
    if len(result.Solids) == 1:
        solid = result.Solids[0]
        if len(solid.Shells) != 1:
            raise RuntimeError("the blend would leave a hollow behind it")
        return solid
    return result


def _corner_wire(wire, point):
    """The section's two sides closed by the chord between their tangent
    points: the corner the wedge is cut from."""
    import Part

    t1, t2 = _touches(wire, point)
    if all(e.Curve.TypeId == "Part::GeomLine" for e in wire.Edges[:2]):
        # Straight sides: a triangle from the apex, lofted under a law as the
        # wedge is (begun at its sides' end, its tangent lines left the
        # wedge's between stations: BOP failed).
        return Part.makePolygon([point, t1, t2, point])
    return Part.Wire([wire.Edges[0], wire.Edges[1], Part.LineSegment(t2, t1).toShape()])


def _lofted_solids(pair):
    import Part

    law = pair.law()
    count = 2 if _constant(law) else STATIONS
    profiles, corners = [], []
    for i in range(count):
        t = i / (count - 1)
        point = pair.start + (pair.end - pair.start) * t
        wire = pair.maker(point, list(pair.normals), law.at(t), pair.convex, law.section)
        profiles.append(wire)
        corners.append(_corner_wire(wire, point))
    wedge = Part.makeLoft(profiles, True, count == 2)
    corner = Part.makeLoft(corners, True, count == 2)  # lofted as the wedge is
    return wedge, corner


def _revolved_solids(pair):
    import Part

    law = pair.law()
    wire = _section(pair.apex, pair.normals, law.points[0][1], pair.convex, law.section)
    point, d = pair.axis
    wedge = Part.Face(wire).revolve(point, d, 360.0)
    corner = Part.Face(_corner_wire(wire, pair.apex)).revolve(point, d, 360.0)
    return _solid(wedge), _solid(corner)


def _solid(shape):
    import Part

    if shape.ShapeType == "Solid":
        return shape
    if shape.Solids:
        return shape.Solids[0]
    return Part.Solid(Part.Shell(shape.Faces))


def blend(shape, faces, size):
    """Plan and build in one go; raises :class:`NotBuildable` or RuntimeError."""
    return build(shape, plan(shape, faces, size))


def solve(shape, faces, size):
    """``(result, message)``: the blend, validated, and what was built; or
    ``None`` and why not. Never raises for a request that does not fit."""
    from freecad.blend import validate

    try:
        result = blend(shape, faces, size)
    except NotBuildable as exc:
        return None, "Not blended face to face: %s." % exc
    except Exception as exc:  # noqa: BLE001 - OCCT raises its own types
        return None, "Not blended face to face: the construction failed (%s)." % exc
    verdict = validate.validate(result, shape)
    if not verdict:
        return None, "Not blended face to face: the result is not sound (%s)." % (
            "; ".join(verdict.reasons))
    return result, "Blended face to face: volume %+.3f mm^3." % (result.Volume - shape.Volume)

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
  on a D, a pad's outline). Every cross-section is the rolling ball between
  a line and a circle, or two circles (``surface.rolled``), its sides arcs
  on the cylinders; round or G2 (``surface._rolled_g2``: meeting each face
  with its own curvature), constant or a law along the blend (swept along
  the apex line, the Booleans fuzzy if plain ones are not sound).
- **Revolved**: a plane square to an axis and cylinders, cones, tori and
  spheres on it (a chamfered boss's or hole's rim, a boss's root, a sphere
  cap's rim, a domed boss, two spheres). In a half-plane through the axis a
  plane, cylinder or cone is a line and a sphere or torus a circle, so the
  ball's section there (the flat one between lines, ``surface.rolled``'s
  with a circle), turned all the way round, is exact: round or G2,
  constant; or a law round the axis from the
  first curved face's seam, its way, ending at the size it starts (swept
  along the apex's circle in two halves, as a closed edge's law is).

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

#: The surfaces blended face to face.
KINDS = ("Part::GeomPlane", "Part::GeomCylinder", "Part::GeomCone", "Part::GeomSphere",
         "Part::GeomToroid")

#: The fuzzy values (mm) the corner and wedge are tried at in turn, until
#: the result is sound. A ball changing size along a cylinder touches it
#: along a curve its B-spline face only nearly lies on, and plain BOP splits
#: the part or leaves no solid there now and then; fuzzy, it comes out sound
#: (measured, 26.3: 4 of 6 such laws plain, 10 of 12 by 1e-3).
FUZZY = (0.0, 1e-4, 1e-3)


class NotBuildable(Exception):
    """These two faces cannot be blended face to face (yet)."""


class Pair:
    """A planned blend along a line: the apex from ``start`` to ``end``, the
    faces' normals there, convex or not, the size (a number or a
    ``geometry.Law`` along the line), and the section maker
    ``maker(point, normals, radius, convex, section)``."""

    def __init__(self, start, end, normals, convex, size, maker=None, faces=()):
        self.start = start
        self.end = end
        self.normals = normals
        self.convex = convex
        self.size = size
        self.maker = maker or _section
        self.faces = tuple(faces)

    def law(self):
        return _law(self.size)


class Revolved:
    """A planned blend turned all the way round ``axis`` (point, direction):
    its section at ``apex`` in the half-plane where a law starts, the size
    going round the right way about the axis's direction."""

    def __init__(self, apex, normals, convex, size, axis, maker=None, faces=()):
        self.apex = apex
        self.normals = normals
        self.convex = convex
        self.size = size
        self.axis = axis
        self.maker = maker or _section
        self.faces = tuple(faces)

    def turned(self, t):
        """The apex and normals ``t`` of the way round."""
        import FreeCAD

        point, d = self.axis
        turn = FreeCAD.Rotation(d, 360.0 * t)
        return turn.multVec(self.apex - point) + point, [turn.multVec(n) for n in self.normals]

    def law(self):
        return _law(self.size)

    def section(self, t, corner=False):
        """The section ``t`` of the way round, or the corner it is cut from."""
        apex, normals = self.turned(t)
        law = self.law()
        wire = self.maker(apex, normals, law.at(t), self.convex, law.section)
        return _corner_wire(wire, apex) if corner else wire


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
    if not kinds <= set(KINDS):
        raise NotBuildable("only flat, cylindrical, conical, spherical and toroidal "
                           "faces are blended face to face yet")
    axis = _common_axis(faces)
    if axis is not None:
        return _revolved(shape, faces, size, axis, shared)
    if kinds & {"Part::GeomSphere", "Part::GeomToroid"}:
        raise NotBuildable("a sphere or a torus is blended face to face only with a "
                           "face turned about one axis with it")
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
    return Pair(base + d * first, base + d * last, normals, convex, size, maker, faces)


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
    import Part

    from freecad.blend import surface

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
    if s.TypeId in ("Part::GeomCylinder", "Part::GeomToroid"):
        return s.Center, s.Axis * (1 / s.Axis.Length)
    if s.TypeId == "Part::GeomCone":
        return s.Apex, s.Axis * (1 / s.Axis.Length)
    return None


def _common_axis(faces):
    """The axis every cylinder, cone and torus turns about, every sphere's
    centre on it and every plane square to it: ``(point, direction)``, or
    ``None``. A sphere turns about any line through its centre: with a plane,
    the plane's normal through it; with another sphere, the line through
    both centres."""
    axes = [a for a in (_axis_of(f) for f in faces) if a is not None]
    centres = [f.Surface.Center for f in faces if f.Surface.TypeId == "Part::GeomSphere"]
    if not axes and len(centres) == 2:
        run = centres[1] - centres[0]
        if run.Length < 1e-9:
            return None  # one centre: the spheres never meet, or are one
        axes = [(centres[0], run * (1 / run.Length))]
    elif not axes and centres:
        plane = next(f for f in faces if f.Surface.TypeId == "Part::GeomPlane")
        axes = [(centres[0], _normal(plane))]
    if not axes:
        return None
    point, d = axes[0]
    for c in centres:
        off = c - point
        if (off - d * off.dot(d)).Length > 1e-7:
            return None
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
    if not _constant(law) and abs(law.at(0.0) - law.at(1.0)) > 1e-9:
        raise NotBuildable("the blend goes all the way round, and its law ends at a "
                           "different size from the one it starts at")
    out = _start(faces, point, d)
    traces = _meridian(faces, (point, d), point + out)
    meets = _meet([trace[:3] for trace in traces], d.cross(out))
    meets = [p for p in meets if (p - point - d * d.dot(p - point)).dot(out) > 1e-9]
    if not meets:
        if all(trace[0] == "line" for trace in traces):
            raise NotBuildable("the faces are parallel in every section through the "
                               "axis: no one ball touches both")
        raise NotBuildable("the faces' surfaces do not meet, so there is no corner "
                           "between them to round")
    free = [p for p in meets if not _on_shared(p, shared)]
    if not free:
        raise NotBuildable("the faces share an edge: blend that edge instead")
    import Part

    apex = min(free, key=lambda p: sum(f.distToShape(Part.Vertex(p))[0] for f in faces))
    normals = tuple(_normal_at(f, apex) for f in faces)
    convex = _convex_at(shape, apex)
    maker = None
    if any(trace[0] == "circle" for trace in traces):
        from freecad.blend import surface

        def meridian(at, normals):
            return [(kind, a, b, n) for (kind, a, b), n in zip(
                (trace[:3] for trace in _meridian(faces, (point, d), at, normals)),
                normals, strict=True)]

        maker = surface.rolled(list(faces), meridian)
    planned = Revolved(apex, normals, convex, size, (point, d), maker, faces)
    sizes = (0.0,) if _constant(law) else tuple(k / STATIONS for k in range(STATIONS))
    for t in sizes:
        try:
            wire = planned.section(t)
        except RuntimeError as exc:  # the ball does not fit between the traces
            raise NotBuildable(str(exc)) from exc
        turn = FreeCAD.Rotation(d, 360.0 * t)
        across = turn.multVec(out)
        for v in wire.Vertexes:
            q = v.Point - point
            if (q - d * q.dot(d)).dot(across) < 1e-9:
                raise NotBuildable("the ball's section reaches the axis")
        for face, touch in zip(faces, _touches(wire, turn.multVec(apex - point) + point),
                               strict=True):
            for k in range(ROUND):
                turned = FreeCAD.Rotation(d, 360.0 * k / ROUND).multVec(touch - point) + point
                if not face.isInside(turned, 1e-6, True):
                    raise NotBuildable("the ball's tangent circle runs off one of the faces")
    return planned


def _start(faces, point, d):
    """The half-plane a law starts in: where the first curved face's
    surface does (its seam, where the sharp edge's circle starts), its way
    round; for a sphere not turned about its own axis, any."""
    import FreeCAD

    for f in faces:
        if f.Surface.TypeId == "Part::GeomPlane":
            continue
        out = f.Surface.value(0.0, 0.0) - point
        out = out - d * out.dot(d)
        if out.Length > 1e-6:
            return out * (1 / out.Length)
    out = d.cross(FreeCAD.Vector(1, 0, 0))
    if out.Length < 1e-6:
        out = d.cross(FreeCAD.Vector(0, 1, 0))
    return out * (1 / out.Length)


def _meridian(faces, axis, at, normals=None):
    """Each face's trace in the half-plane through the axis and ``at``:
    ``("line", point on it, direction)`` for a plane, cylinder or cone, or
    ``("circle", centre, radius)`` for a sphere or torus. Given ``normals``
    (the section's), a line runs square to its normal, as ``surface.rolled``
    wants."""
    point, d = axis
    out = at - point
    out = out - d * out.dot(d)
    out.normalize()
    found = []
    for k, f in enumerate(faces):
        s = f.Surface
        kind = s.TypeId
        if kind == "Part::GeomSphere":
            found.append(("circle", s.Center, s.Radius))
            continue
        if kind == "Part::GeomToroid":
            found.append(("circle", s.Center + out * s.MajorRadius, s.MinorRadius))
            continue
        if normals is not None:
            found.append(("line", at, d.cross(out).cross(normals[k])))
        elif kind == "Part::GeomPlane":
            found.append(("line", point + d * d.dot(s.Position - point), out))
        elif kind == "Part::GeomCylinder":
            found.append(("line", point + out * s.Radius, d))
        else:  # a cone: its line from the apex through its reference circle
            run = s.Center + out * s.Radius - s.Apex
            found.append(("line", s.Apex, run * (1 / run.Length)))
    return found


# -- build ---------------------------------------------------------------------

def build(shape, pair, fuzzy=0.0):
    """The part with the blend: its corner made whole, then its wedge cut
    out (convex) or fused on (concave), the Booleans at ``fuzzy``."""
    if isinstance(pair, Revolved):
        wedge, corner = _revolved_solids(pair)
    elif pair.maker is not _section and not _constant(pair.law()):
        wedge, corner = _reaching_solids(pair)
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
    if pair.convex:
        whole = shape.fuse([corner], fuzzy)
        made = whole.cut([wedge], fuzzy)
        change = whole.Volume - made.Volume
    else:
        whole = shape.cut([corner], fuzzy)
        made = whole.fuse([wedge], fuzzy)
        change = made.Volume - whole.Volume
    # The wedge lies inside the corner made whole (or emptied), so it takes
    # off (puts on) all of its volume. A Boolean that went wrong can take off
    # nothing and still be sound: the chamfer just filled in (measured, 26.3:
    # a G2 law on a D seam came back the sharp D).
    if abs(change - wedge.Volume) > 1e-3 * wedge.Volume + 1e-6:
        raise RuntimeError("the wedge's Boolean took %.4g mm^3 of its %.4g"
                           % (change, wedge.Volume))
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


def _reaching_solids(pair):
    """A size changing along a cylinder. Lofted, a section's side on the
    cylinder comes out a B-spline only near it, and BOP goes wrong against
    the face it nearly lies on (measured, 26.3: the cut took nothing off or
    left no solid). So the corner is the faces' own half-spaces, within a
    section that reaches out past the faces (into the air, convex; into the
    material, concave) and is closed by a chord: its sides are the faces
    themselves. The wedge is swept along the apex line, as a closed edge's
    is, which BOP takes where a loft through the same sections fails.

    The corner's section crosses each face halfway between the face's edge
    nearest the apex and the tangent point, not at the tangent point: there
    its edge and the wedge's, each only near the other, leave slivers (a
    bulging law failed BOP so). From there to the tangent point the face is
    already there, so nothing is missed."""
    import Part

    from freecad.blend import surface

    law = pair.law()
    sign = 1.0 if pair.convex else -1.0
    reach = 4 * max(f.BoundBox.DiagonalLength for f in pair.faces)
    wedges, chords = [], []
    for i in range(STATIONS + 1):
        t = i / STATIONS
        point = pair.start + (pair.end - pair.start) * t
        radius = law.at(t)
        wire = pair.maker(point, list(pair.normals), radius, pair.convex, law.section)
        wedges.append(wire)
        crossings = [_crossing(f, point, touch, radius)
                     for f, touch in zip(pair.faces, _touches(wire, point), strict=True)]
        (a1, n1), (a2, n2) = crossings
        tip = point + (pair.normals[0] + pair.normals[1]) * (sign * radius)
        # Every section begins at the first crossing, the same way round: a
        # loft through wires begun anywhere twists.
        out = Part.makePolygon([a1, a1 + n1 * (sign * radius), tip,
                                a2 + n2 * (sign * radius), a2]).Edges
        chords.append(Part.Wire(out + [Part.LineSegment(a2, a1).toShape()]))
    spine = Part.LineSegment(pair.start, pair.end).toShape()
    wedge = _solid(surface._sweep_piece(spine, pair.normals[0], wedges))
    corner = Part.makeLoft(chords, True, False)
    for face in pair.faces:
        corner = corner.common(_behind(face, -sign, reach))
    return wedge, _solid(corner)


def _crossing(face, point, touch, radius):
    """Where the corner's section crosses ``face``, and the face's normal
    there: halfway from the face's edge nearest the apex ``point`` to the
    tangent point ``touch``; a little past the tangent point if the face
    begins there."""
    import Part

    edge = face.distToShape(Part.Vertex(point))[1][0][0]
    if (touch - edge).Length > 1e-3 * radius:
        at = (edge + touch) * 0.5
    else:
        at = touch + (touch - point) * 0.1
    return at, _normal_at(face, at)


def _behind(face, side, reach):
    """The side of ``face``'s surface its normal points away from
    (``side`` -1) or towards (+1), out to ``reach``."""
    import FreeCAD
    import Part

    s = face.Surface
    middle = face.CenterOfMass
    u, v = s.parameter(middle)
    middle = s.value(u, v)  # a curved face's centre of mass is off its surface
    n = _normal_at(face, middle)
    if s.TypeId == "Part::GeomPlane":
        sheet = Part.Plane(middle, n).toShape(-reach, reach, -reach, reach)
        return sheet.extrude(n * (side * reach))
    if s.TypeId == "Part::GeomSphere":
        solid = Part.makeSphere(s.Radius, s.Center)
        outward = n.dot(middle - s.Center) > 0
    else:
        axis = s.Axis * (1 / s.Axis.Length)
        if s.TypeId == "Part::GeomToroid":
            solid = Part.makeTorus(s.MajorRadius, s.MinorRadius, s.Center, axis)
            off = middle - s.Center
            radial = off - axis * off.dot(axis)
            tube = s.Center + radial * (s.MajorRadius / radial.Length)
            outward = n.dot(middle - tube) > 0
        elif s.TypeId == "Part::GeomCone":
            run = axis if (middle - s.Apex).dot(axis) > 0 else axis * -1
            solid = Part.makeCone(0.0, reach * math.tan(s.SemiAngle), reach, s.Apex, run)
            off = middle - s.Apex
            outward = n.dot(off - axis * off.dot(axis)) > 0
        else:
            solid = Part.makeCylinder(s.Radius, 2 * reach, s.Center - axis * reach, axis)
            off = middle - s.Center
            outward = n.dot(off - axis * off.dot(axis)) > 0
    if outward == (side < 0):  # towards the inside: the solid itself
        return solid
    box = Part.makeBox(2 * reach, 2 * reach, 2 * reach,
                       middle - FreeCAD.Vector(reach, reach, reach))
    return box.cut(solid)


def _revolved_solids(pair):
    import Part

    point, d = pair.axis
    if not _constant(pair.law()):
        wedge = _swept_round(pair, pair.section)
        if pair.maker is _section:
            return wedge, _swept_round(pair, lambda t: pair.section(t, True))
        # A side on a sphere or torus, swept, lies only near it, and BOP
        # fails against the face (the cut took nothing off): the corner is
        # the faces' own insides within a section reaching past them, as
        # running one way.
        sign = 1.0 if pair.convex else -1.0
        reach = 4 * max(f.BoundBox.DiagonalLength for f in pair.faces)
        corner = _swept_round(pair, lambda t: _reaching(pair, t, sign))
        for face in pair.faces:
            corner = corner.common(_behind(face, -sign, reach))
        return wedge, _solid(corner)
    wire = pair.section(0.0)
    wedge = Part.Face(wire).revolve(point, d, 360.0)
    corner = Part.Face(pair.section(0.0, True)).revolve(point, d, 360.0)
    return _solid(wedge), _solid(corner)


def _reaching(pair, t, sign):
    """The corner's section ``t`` of the way round, reaching out past the
    faces and closed by a chord across them (``_reaching_solids``)."""
    import Part

    apex, normals = pair.turned(t)
    law = pair.law()
    radius = law.at(t)
    wire = pair.maker(apex, normals, radius, pair.convex, law.section)
    (a1, n1), (a2, n2) = [_crossing(f, apex, touch, radius)
                          for f, touch in zip(pair.faces, _touches(wire, apex), strict=True)]
    tip = apex + (normals[0] + normals[1]) * (sign * radius)
    out = Part.makePolygon([a1, a1 + n1 * (sign * radius), tip,
                            a2 + n2 * (sign * radius), a2]).Edges
    return Part.Wire(out + [Part.LineSegment(a2, a1).toShape()])


def _swept_round(pair, sections):
    """``sections(t)``, changing going round, swept along the apex's
    circle in two open halves, as a closed edge's wedge is (a closed spine
    with several sections does not build)."""
    import Part

    from freecad.blend import surface

    point, d = pair.axis
    off = pair.apex - point
    centre = point + d * off.dot(d)
    radial = pair.apex - centre
    circle = Part.Circle(centre, d, radial.Length)
    circle.XAxis = radial
    halves = []
    for a, b in ((0.0, 0.5), (0.5, 1.0)):
        ts = [a + (b - a) * i / STATIONS for i in range(STATIONS + 1)]
        spine = Part.Edge(circle, 2 * math.pi * a, 2 * math.pi * b)
        halves.append(surface._sweep_piece(spine, d, [sections(t) for t in ts]))
    solid = halves[0].fuse(halves[1]).removeSplitter()
    return _solid(solid)


def _solid(shape):
    import Part

    if shape.ShapeType == "Solid":
        return shape
    if shape.Solids:
        return shape.Solids[0]
    return Part.Solid(Part.Shell(shape.Faces))


def _built(shape, pair):
    """``(result, None)``: the first sound build of :data:`FUZZY`; or
    ``(None, why)``, why the first try failed."""
    from freecad.blend import validate

    why = None
    for fuzzy in FUZZY:
        try:
            result = build(shape, pair, fuzzy)
        except Exception as exc:  # noqa: BLE001 - OCCT raises its own types
            why = why or "the construction failed (%s)" % exc
            continue
        verdict = validate.validate(result, shape)
        if verdict:
            return result, None
        why = why or "the result is not sound (%s)" % "; ".join(verdict.reasons)
    return None, ("the blend could not be joined to the part soundly, plain or fuzzy "
                  "(first try: %s)" % why)


def blend(shape, faces, size):
    """Plan and build in one go; raises :class:`NotBuildable` or RuntimeError."""
    result, why = _built(shape, plan(shape, faces, size))
    if result is None:
        raise RuntimeError(why)
    return result


def solve(shape, faces, size):
    """``(result, message)``: the blend, validated, and what was built; or
    ``None`` and why not. Never raises for a request that does not fit."""
    try:
        result, why = _built(shape, plan(shape, faces, size))
    except NotBuildable as exc:
        return None, "Not blended face to face: %s." % exc
    except Exception as exc:  # noqa: BLE001 - OCCT raises its own types
        return None, "Not blended face to face: the construction failed (%s)." % exc
    if result is None:
        return None, "Not blended face to face: %s." % why
    return result, "Blended face to face: volume %+.3f mm^3." % (result.Volume - shape.Volume)

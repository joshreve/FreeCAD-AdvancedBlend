# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Face-to-face blends: a rolling ball between two faces that share no edge.

``Part::Fillet`` takes edges only. Asked for two faces instead, the ball
rolls on both, and whatever lies between them is taken off (the ball inside
the material: a convex blend, which removes a chamfer, a narrow land or a
step between the faces) or filled (the ball outside it: a concave blend,
which fills an inside chamfer or a gap at an inside corner).

Between two flat faces the ball's centre runs along a line, and the blend is
the edge blend the faces' planes would have had where they meet: the same
section (``surface._profile``: round or G2, constant or a law along the
line), lofted along that line, which is not an edge of the part. The wedge
runs where both of the ball's tangent lines lie on their faces, and is cut
out (convex) or fused on (concave).

Scope: two flat faces of one solid, not parallel, sharing no edge, facing
both away from each other (convex) or both towards (concave), their tangent
lines running the same length. Anything else is refused with the reason.
"""
import math

from freecad.blend import geometry

#: A varying size is lofted through this many cross-sections.
STATIONS = 19

#: How closely the two tangent lines' ends must agree along the blend (mm).
ENDS = 1e-6


class NotBuildable(Exception):
    """These two faces cannot be blended face to face (yet)."""


class Pair:
    """A planned face-to-face blend: the line the ball's section follows
    (``start`` to ``end``), the faces' normals, convex or not, and the size
    (a number or a ``geometry.Law`` along the line)."""

    def __init__(self, start, end, normals, convex, size):
        self.start = start
        self.end = end
        self.normals = normals
        self.convex = convex
        self.size = size

    def law(self):
        if isinstance(self.size, geometry.Law):
            return self.size
        return geometry.Law([(0.0, float(self.size))])


def _normal(face):
    u0, u1, v0, v1 = face.ParameterRange
    n = face.normalAt((u0 + u1) / 2, (v0 + v1) / 2)
    n.normalize()
    return n


def _shared(a, b):
    return any(e.isSame(f) for e in a.Edges for f in b.Edges)


def plan(shape, faces, size):
    """The blend between ``faces`` (two faces of ``shape``) at ``size``;
    raises :class:`NotBuildable` saying why not."""
    if len(faces) != 2:
        raise NotBuildable("a face-to-face blend takes two faces")
    one, other = faces
    if one.isSame(other):
        raise NotBuildable("the two faces are the same face")
    if any(f.Surface.TypeId != "Part::GeomPlane" for f in faces):
        raise NotBuildable("only flat faces are blended face to face yet")
    if _shared(one, other):
        raise NotBuildable("the faces share an edge: blend that edge instead")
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
    law = Pair(base, base, (n1, n2), convex, size).law()
    reach = 4 * shape.BoundBox.DiagonalLength
    spans = []
    for t in (0.0, 0.5, 1.0) if not _constant(law) else (0.0,):
        r = law.at(t) if not _constant(law) else law.points[0][1]
        wire = _section(base, (n1, n2), r, convex, law.section)
        touches = _touches(wire, base)
        for face, touch in zip(faces, touches, strict=True):
            spans.append(_along(face, touch, d, base, reach))
    first = max(s[0] for s in spans)
    last = min(s[1] for s in spans)
    if any(abs(s[0] - first) > ENDS or abs(s[1] - last) > ENDS for s in spans):
        raise NotBuildable("the ball's tangent lines run off their faces at different "
                           "places along the blend")
    if last - first < 1e-6:
        raise NotBuildable("the ball's tangent lines do not lie on their faces")
    return Pair(base + d * first, base + d * last, (n1, n2), convex, size)


def _constant(law):
    return all(abs(r - law.points[0][1]) < 1e-12 for _, r in law.points)


def _section(point, normals, radius, convex, section):
    from freecad.blend import surface

    return surface._profile(point, list(normals), radius, convex, section)


def _touches(wire, point):
    """The section's two tangent points: its straight sides' far ends, on
    the first face's plane and then the second's."""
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


def build(shape, pair):
    """The part with the blend: its wedge cut out (convex) or fused on."""
    import Part

    law = pair.law()
    count = 2 if _constant(law) else STATIONS
    profiles, triangles = [], []
    for i in range(count):
        t = i / (count - 1)
        point = pair.start + (pair.end - pair.start) * t
        wire = _section(point, pair.normals, law.at(t), pair.convex, law.section)
        profiles.append(wire)
        t1, t2 = _touches(wire, point)
        triangles.append(Part.makePolygon([point, t1, t2, point]))
    wedge = Part.makeLoft(profiles, True, count == 2)
    corner = Part.makeLoft(triangles, True, count == 2)  # lofted as the wedge is
    for solid in (wedge, corner):
        if not solid.isValid() or solid.Volume <= 0:
            raise RuntimeError("the blend's wedge did not form a solid")
    # Whatever lies between the faces goes, and the ball's section is all
    # that is left there: the corner between the planes and the tangent
    # lines is first made whole (convex: filled; concave: emptied), then the
    # wedge taken off it or put in. A plain cut alone would miss where the
    # ball's arc lies outside the part (a 1 mm chamfer under an r 1 round).
    made = shape.fuse(corner).cut(wedge) if pair.convex else shape.cut(corner).fuse(wedge)
    result = made.removeSplitter()
    if len(result.Solids) == 1:
        solid = result.Solids[0]
        if len(solid.Shells) != 1:
            raise RuntimeError("the blend would leave a hollow behind it")
        return solid
    return result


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

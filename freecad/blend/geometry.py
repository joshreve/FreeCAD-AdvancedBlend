# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Small geometric helpers shared by the solver, pre-flight and validation.

A *spec* is ``(edge, radius)``, ``(edge, r1, r2)`` or ``(edge, Law)``: a
constant fillet, a linear taper from ``r1`` at the edge's start to ``r2`` at its
end, or a radius law with any number of points and a choice of cross-section.
OCCT builds the first two; a Law is built from surfaces (``surface.py``).
"""
import math

CIRCULAR = "circular"

#: What FreeCAD says when OCCT dereferences a bad pointer. On Windows it turns
#: the access violation into an exception and the process lives on (#1822 on
#: 26.3, #1808 on 1.1), but OCCT's state can no longer be trusted.
FAULT = "Access violation"


class KernelFault(RuntimeError):
    """OCCT faulted. Never swallowed: the solver stops in this process."""


def reraise_fault(exc):
    """Call from any ``except Exception`` around an OCCT build."""
    if isinstance(exc, KernelFault):
        raise exc
    if FAULT in str(exc):
        raise KernelFault(str(exc)) from exc
G2 = "g2"


class Law:
    """A radius that varies along an edge, smoothly through given points.

    ``points`` are ``(t, radius)`` with ``t`` from 0 at the edge's start to 1
    at its end. Between them the radius follows a monotone cubic (it never
    overshoots the points). ``section`` is ``CIRCULAR``, a rolling ball, or
    ``G2``, which meets each face with matching curvature as well as tangent.
    """

    def __init__(self, points, section=CIRCULAR):
        points = sorted((float(t), float(r)) for t, r in points)
        if not points:
            raise ValueError("a radius law needs at least one point")
        if len(points) == 1:
            points = [(0.0, points[0][1]), (1.0, points[0][1])]
        if points[0][0] > 0:
            points.insert(0, (0.0, points[0][1]))
        if points[-1][0] < 1:
            points.append((1.0, points[-1][1]))
        if section not in (CIRCULAR, G2):
            raise ValueError("section must be %r or %r" % (CIRCULAR, G2))
        self.points = points
        self.section = section

    def __repr__(self):
        return "Law(%r, %r)" % (self.points, self.section)

    def __eq__(self, other):
        return (isinstance(other, Law) and self.points == other.points
                and self.section == other.section)

    def __hash__(self):
        return hash((tuple(self.points), self.section))

    @property
    def largest(self):
        return max(r for _, r in self.points)

    @property
    def smallest(self):
        return min(r for _, r in self.points)

    def at(self, t):
        """The radius at ``t`` (Fritsch-Carlson monotone cubic)."""
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        t = min(max(t, xs[0]), xs[-1])
        k = 0
        while k < len(xs) - 2 and t > xs[k + 1]:
            k += 1
        slopes = self._slopes(xs, ys)
        h = xs[k + 1] - xs[k]
        if h <= 0:
            return ys[k]
        s = (t - xs[k]) / h
        h00 = 2 * s ** 3 - 3 * s ** 2 + 1
        h10 = s ** 3 - 2 * s ** 2 + s
        h01 = -2 * s ** 3 + 3 * s ** 2
        h11 = s ** 3 - s ** 2
        return h00 * ys[k] + h10 * h * slopes[k] + h01 * ys[k + 1] + h11 * h * slopes[k + 1]

    @staticmethod
    def _slopes(xs, ys):
        n = len(xs)
        secants = [(ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) if xs[i + 1] > xs[i] else 0.0
                   for i in range(n - 1)]
        slopes = [secants[0]] + [
            0.0 if secants[i - 1] * secants[i] <= 0 else (secants[i - 1] + secants[i]) / 2
            for i in range(1, n - 1)] + [secants[-1]]
        for i in range(n - 1):
            if secants[i] == 0:
                slopes[i] = slopes[i + 1] = 0.0
                continue
            a, b = slopes[i] / secants[i], slopes[i + 1] / secants[i]
            if a * a + b * b > 9:
                tau = 3 / math.sqrt(a * a + b * b)
                slopes[i], slopes[i + 1] = tau * a * secants[i], tau * b * secants[i]
        return slopes

    @classmethod
    def parse(cls, text, section=CIRCULAR):
        """``"0:1, 0.5:3, 1:1"`` -> Law. Empty text -> None."""
        text = (text or "").strip()
        if not text:
            return None
        points = []
        for item in text.replace(";", ",").split(","):
            t, _, r = item.strip().partition(":")
            points.append((float(t), float(r)))
        return cls(points, section)

    def format(self):
        return ", ".join("%g:%g" % (t, r) for t, r in self.points)


def is_law(spec):
    return len(spec) == 2 and isinstance(spec[1], Law)


class Chamfer:
    """A chamfer's size, in a spec's radius place: ``(edge, Chamfer(2.0))``.

    ``distance`` is how far it cuts back along one face from the edge, and
    ``other`` along the other face (the same when not given). Its section is a
    straight line where a fillet's is an arc, so it meets each face its
    distance away whatever the faces' angle, and takes a triangle.

    Which face takes ``distance``: the one ``first`` lies on, a point on it
    near the edge (``first_point``). OCCT, and so ``Part::Chamfer``, give the
    first distance to the edge's first face in its ancestor order, which an
    upstream change or an earlier pass can reorder, swapping a 1 x 3 chamfer
    into a 3 x 1 without a word; ``chamfer_faces`` puts it back. Without
    ``first``, the edge's first face, as stock does.
    """

    def __init__(self, distance, other=None, first=None, law=None):
        self.distance = float(distance)
        self.other = self.distance if other is None else float(other)
        self.first = first
        # The first distance along the edge (a ``Law``; its section is not
        # used), the other keeping its ratio to it: OCCT has no varying
        # chamfer, so one with a law is built from surfaces.
        if law is not None and all(abs(d - law.points[0][1]) < 1e-12 for _, d in law.points):
            # Constant after all; the other keeps its proportion.
            scale = law.points[0][1] / self.distance if self.distance else 1.0
            self.distance, self.other = law.points[0][1], self.other * scale
            law = None
        self.law = law

    @property
    def equal(self):
        return abs(self.distance - self.other) < 1e-12

    @property
    def ratio(self):
        """The other distance over the first."""
        return self.other / self.distance if self.distance else 1.0

    def at(self, t):
        """``(first, other)`` distance at ``t`` along the edge."""
        d = self.law.at(t) if self.law else self.distance
        return d, d * self.ratio

    @property
    def largest(self):
        top = self.law.largest if self.law else self.distance
        return top * max(1.0, self.ratio)

    @property
    def smallest(self):
        low = self.law.smallest if self.law else self.distance
        return low * min(1.0, self.ratio)

    def _key(self):
        first = None if self.first is None or self.equal else \
            tuple(round(c, 9) for c in self.first)
        law = tuple(self.law.points) if self.law else None
        return (self.distance, self.other, first, law)

    def __repr__(self):
        law = "" if self.law is None else ", law=%r" % self.law.format()
        if self.equal:
            return "Chamfer(%r%s)" % (self.distance, law)
        return "Chamfer(%r, %r%s)" % (self.distance, self.other, law)

    def __eq__(self, other):
        return isinstance(other, Chamfer) and self._key() == other._key()

    def __hash__(self):
        return hash(("chamfer",) + self._key())


def is_chamfer(spec):
    return len(spec) == 2 and isinstance(spec[1], Chamfer)


def first_point(shape, edge, face=None):
    """A point on ``face`` (the edge's first, by default) beside the middle of
    ``edge``, to tell that face from the other one later (``Chamfer.first``)."""
    import Part

    faces = adjacent_faces(shape, edge)
    if face is None:
        if not faces:
            return None
        face = faces[0]
    middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
    tangent = edge.tangentAt((edge.FirstParameter + edge.LastParameter) / 2)
    try:
        u, v = face.Surface.parameter(middle)
        normal = face.normalAt(u, v)
    except Exception:
        return None
    across = tangent.cross(normal)
    if across.Length < 1e-12:
        return None
    across.normalize()
    step = max(min(edge.Length, face.BoundBox.DiagonalLength) * 0.01, 1e-4)
    best = None
    for sign in (1, -1):
        point = middle + across * (sign * step)
        gap = face.distToShape(Part.Vertex(point))[0]
        if best is None or gap < best[0]:
            best = (gap, point)
    return best[1]


def chamfer_faces(shape, edge, chamfer):
    """``(d1, d2)`` in the order OCCT gives them to ``edge``'s faces in
    ``shape``: the distance ``first`` asks for on whichever face it lies on."""
    if chamfer.equal or chamfer.first is None:
        return chamfer.distance, chamfer.other
    if first_index(shape, edge, chamfer) == 1:
        return chamfer.other, chamfer.distance
    return chamfer.distance, chamfer.other


def swapped(chamfer, shape, edge):
    """The same chamfer with its two distances on each other's faces."""
    faces = adjacent_faces(shape, edge)
    if len(faces) != 2:
        return Chamfer(chamfer.other, chamfer.distance, law=chamfer.law)
    now = 0 if first_index(shape, edge, chamfer) == 0 else 1
    return Chamfer(chamfer.distance, chamfer.other,
                   first_point(shape, edge, faces[1 - now]), chamfer.law)


def first_index(shape, edge, chamfer):
    """Which of the edge's faces in ``shape`` (0 or 1) takes ``distance``."""
    if chamfer.first is None:
        return 0
    import Part

    faces = adjacent_faces(shape, edge)
    if len(faces) != 2:
        return 0
    mark = Part.Vertex(chamfer.first)
    return 1 if faces[1].distToShape(mark)[0] < faces[0].distToShape(mark)[0] else 0


def by_angle(shape, edge, distance, angle):
    """The distance along the second face for a chamfer ``distance`` along
    the first face at ``angle`` degrees to it, from the faces' own angle at
    the middle of ``edge``: two sides and their angles make one triangle.
    45 degrees on a box edge is an equal chamfer. Raises ``ValueError`` when
    the line would never reach the second face."""
    wedge = wedge_angle(shape, edge)
    if wedge is None:
        raise ValueError("the angle between this edge's faces cannot be measured")
    theta = math.radians(angle)
    far = math.pi - wedge - theta
    if theta <= 0 or far <= math.radians(0.5):
        raise ValueError(
            "at %g degrees the chamfer would never meet the other face (the faces "
            "meet at %.1f degrees, so it must be under %.1f)"
            % (angle, math.degrees(wedge), math.degrees(math.pi - wedge)))
    return distance * math.sin(theta) / math.sin(far)

#: Edges shorter than this are degenerate (a cone's apex, a sphere's pole).
DEGENERATE = 1e-7

#: Tangents closer than this (radians) count as one smooth run.
TANGENT_ANGLE = math.radians(1.0)


def radii(spec):
    """``(r1, r2)`` for a spec: its radius at the start and at the end."""
    if is_law(spec):
        return spec[1].at(0.0), spec[1].at(1.0)
    if is_chamfer(spec):  # its two distances, one per face
        return spec[1].distance, spec[1].other
    if len(spec) == 2:
        return spec[1], spec[1]
    return spec[1], spec[2]


def largest(spec):
    return spec[1].largest if is_law(spec) or is_chamfer(spec) else max(radii(spec))


def smallest(spec):
    return spec[1].smallest if is_law(spec) or is_chamfer(spec) else min(radii(spec))


def has_corner(shape, edge):
    """False where ``edge``'s two faces meet flat (a seam between tangent or
    coplanar faces): a chamfer has nothing to cut there. True when the angle
    cannot be measured."""
    angle = wedge_angle(shape, edge)
    return angle is None or angle < math.pi - TANGENT_ANGLE


def is_degenerate(edge):
    return edge.Length < DEGENERATE


def shares_vertex(a, b, tolerance=1e-7):
    return any(
        va.Point.distanceToPoint(vb.Point) < tolerance
        for va in a.Vertexes for vb in b.Vertexes
    )


def _tangent_at(edge, point):
    """Tangent at whichever end of ``edge`` is ``point``.

    Not ``Curve.parameter(point)``: on a periodic curve that can answer 0 for
    an arc ending at 2*pi, which is the far end of the arc.
    """
    first, last = edge.FirstParameter, edge.LastParameter
    near_first = edge.valueAt(first).distanceToPoint(point)
    near_last = edge.valueAt(last).distanceToPoint(point)
    return edge.tangentAt(first if near_first <= near_last else last)


def tangent_at_shared_vertex(a, b, tolerance=1e-7):
    """True when ``a`` and ``b`` meet end to end without a corner."""
    for va in a.Vertexes:
        for vb in b.Vertexes:
            if va.Point.distanceToPoint(vb.Point) >= tolerance:
                continue
            try:
                ta = _tangent_at(a, va.Point)
                tb = _tangent_at(b, vb.Point)
            except Exception:
                return False
            if ta.Length < 1e-12 or tb.Length < 1e-12:
                return False
            angle = ta.getAngle(tb)
            if angle < TANGENT_ANGLE or angle > math.pi - TANGENT_ANGLE:
                return True
    return False


def _samples(edge, count=3):
    first, last = edge.FirstParameter, edge.LastParameter
    return [edge.valueAt(first + (last - first) * i / (count - 1)) for i in range(count)]


def locate(shape, edge, tolerance=1e-6, extended=False):
    """The edges of ``shape`` that are what is left of ``edge``.

    A fillet rebuilds its neighbours, so after one pass the edges of the original
    no longer belong to the result: the second ``makeFillet`` on them raises
    "edge does not belong to the shape". What survives is a piece of the same
    curve, perhaps trimmed where a fillet now ends. Find those pieces.

    ``extended`` also accepts an edge that runs on along the same curve past
    the original's ends, as long as it overlaps it: what an edge becomes when
    something that cut it short is suppressed.
    """
    if extended:
        return list(locate(shape, edge, tolerance) or _on_curve(shape, edge, tolerance))
    for candidate in shape.Edges:
        if candidate.isSame(edge):
            return [candidate]
    found = []
    reference = edge.BoundBox
    reference.enlarge(tolerance * 10)
    for candidate in shape.Edges:
        if is_degenerate(candidate) or not reference.intersect(candidate.BoundBox):
            continue
        if all(edge.distToShape(_vertex(p))[0] < tolerance for p in _samples(candidate)):
            found.append(candidate)
    return found


def _on_curve(shape, edge, tolerance):
    found = []
    curve = edge.Curve
    for candidate in shape.Edges:
        if is_degenerate(candidate) or candidate.Curve.TypeId != curve.TypeId:
            continue
        try:
            on = all(curve.value(curve.parameter(p)).distanceToPoint(p) < tolerance
                     for p in _samples(candidate, 5))
        except Exception:
            continue
        if on and candidate.distToShape(edge)[0] < tolerance and \
                candidate.Length > tolerance and _overlaps(candidate, edge, tolerance):
            found.append(candidate)
    return found


def _overlaps(a, b, tolerance):
    """More than touching: some of ``b``'s length lies on ``a``."""
    return any(a.distToShape(_vertex(p))[0] < tolerance for p in _samples(b, 5)[1:-1])


def _vertex(point):
    import Part
    return Part.Vertex(point)


def adjacent_faces(shape, edge):
    try:
        import Part
        return shape.ancestorsOfType(edge, Part.Face)
    except Exception:
        return [f for f in shape.Faces if any(e.isSame(edge) for e in f.Edges)]


def wedge_angle(shape, edge):
    """The angle of the wedge a fillet rounds off, in radians.

    90 degrees on a box edge, 36 at a star's point. The same number serves a
    concave edge, where it is the angle of the empty wedge being filled.
    Returns ``None`` when it cannot be measured.
    """
    faces = adjacent_faces(shape, edge)
    if len(faces) != 2:
        return None
    middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
    normals = []
    for face in faces:
        try:
            u, v = face.Surface.parameter(middle)
            normals.append(face.normalAt(u, v))
        except Exception:
            return None
    between = normals[0].getAngle(normals[1])
    return math.pi - between


def wedge_area(radius, angle):
    """Cross-section a fillet of ``radius`` removes (or adds) in a wedge of ``angle``."""
    half = max(angle, math.radians(2.0)) / 2.0
    return radius * radius * (1.0 / math.tan(half) - (math.pi - 2 * half) / 2.0)


def chamfer_area(distance, angle, other=None):
    """Cross-section a chamfer of ``distance`` (and ``other`` along the second
    face) takes off (or adds to) a wedge of ``angle``: the triangle with those
    two sides along its faces."""
    other = distance if other is None else other
    return 0.5 * distance * other * math.sin(angle)


def tangent_chain(shape, edge):
    """Every edge of ``shape`` reached from ``edge`` across smooth joins.

    What a user means by "this edge" on a rounded part: the whole run that
    continues without a corner. Corners stop it; so do degenerate edges.
    """
    chain = [edge]
    frontier = [edge]
    while frontier:
        current = frontier.pop()
        for other in shape.Edges:
            if is_degenerate(other) or any(other.isSame(seen) for seen in chain):
                continue
            if shares_vertex(current, other) and tangent_at_shared_vertex(current, other):
                chain.append(other)
                frontier.append(other)
    return chain

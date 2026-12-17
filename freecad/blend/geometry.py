"""Small geometric helpers shared by the solver, pre-flight and validation.

A *spec* is ``(edge, radius)`` or ``(edge, r1, r2)``: a constant fillet, or a
linear taper from ``r1`` at the edge's start to ``r2`` at its end.
"""
import math

#: Edges shorter than this are degenerate (a cone's apex, a sphere's pole).
DEGENERATE = 1e-7

#: Tangents closer than this (radians) count as one smooth run.
TANGENT_ANGLE = math.radians(1.0)


def radii(spec):
    """``(r1, r2)`` for a spec; equal for a constant fillet."""
    if len(spec) == 2:
        return spec[1], spec[1]
    return spec[1], spec[2]


def largest(spec):
    return max(radii(spec))


def smallest(spec):
    return min(radii(spec))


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


def locate(shape, edge, tolerance=1e-6):
    """The edges of ``shape`` that are what is left of ``edge``.

    A fillet rebuilds its neighbours, so after one pass the edges of the original
    no longer belong to the result: the second ``makeFillet`` on them raises
    "edge does not belong to the shape". What survives is a piece of the same
    curve, perhaps trimmed where a fillet now ends. Find those pieces.
    """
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

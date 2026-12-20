# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Pre-flight feasibility: refuse impossible radii before OCCT is asked.

Oversized fillets are not merely a failed build. Upstream they crash inside
``PerformFilletOnVertex`` and take the application down (OCCT #1808, #1822), and
on the installed build an oversized radius quietly returns an invalid solid.

**A fillet expands perpendicular to its edge.** The edge's own length does not
bound the radius, and neither does the part's overall bounding box: a 2 mm fillet
on the corner edge of a 50x50x1.5 plate is fine, even though the edge is 1.5 mm
long and the plate is 1.5 mm thick, because the fillet runs along that edge and
expands into the 50 mm plan directions. The binding constraint is how far the
*adjacent* edges run.

Getting this wrong in the first draft made the solver refuse three cases that
stock FreeCAD builds correctly, which the corpus caught on its first run. A false
refusal is its own failure mode, so the gate is deliberately two-tier: hard-refuse
only what is likely to crash, and let validation arbitrate everything else.
"""

import math

from freecad.blend import geometry

#: Below this fraction of the hard limit, nothing is reported at all.
_WARN_FRACTION = 0.95

REFUSE = "refuse"
WARN = "warn"


def _neighbour_bound(shape, edge, others, chamfer=False):
    """The tightest bound the edges meeting ``edge`` put on its radius.

    A fillet meets each face it joins ``r * cot(a / 2)`` from the edge, ``a``
    the wedge's angle: its radius on a box's edge, a fifth of it where two flats
    meet at a shallow crease. So a neighbour of length L allows ``L / reach``,
    or half that when a fillet is also coming from its far end. Bounding every
    edge by L, as if each met its faces at a right angle, refused fillets stock
    builds on a faceted arch. The bound is only ever relaxed this way: at a
    point sharper than a right angle (a star's), where the geometry says a
    third, stock builds what that would refuse.

    A neighbour being filleted too is the next edge of an outline, and meets
    this one's fillet at a corner: each takes ``r * cot(b / 2)`` of the other,
    ``b`` the corner's angle. A box's corner is a right angle, so its radius
    again; a sixteen-sided prism's top outline, a fifth.

    The room a neighbour gives does not stop at its far end when the face the
    fillet grows across carries on past a shallow crease nobody is filleting:
    the fillet crosses onto the next flat, as OCCT's does on a roof of several.
    ``others`` are the edges being filleted alongside; ``None`` means unknown,
    so every far end is assumed to be filleted.

    Three kinds of neighbour bound nothing and are skipped: a degenerate edge (a
    cone's apex, a sphere's pole); one that carries on tangentially, the next
    edge of a smooth chain, which the fillet runs along rather than into; and a
    curved one, along which "how far the fillet reaches" has no simple answer.
    Validation arbitrates those.

    A chamfer (``chamfer=True``) meets each face its distance away whatever
    their angle, so its reach is 1. It runs on over a shallow crease as a
    fillet does (stock's chamfers a roof's eave past its first flat). Where
    two chamfers meet at a corner they take ``d * cot(b / 2)`` of each other,
    as fillets do: the same offset lines. ``chamfer`` may be the ``(d1, d2)``
    a chamfer takes on the edge's two faces (``geometry.chamfer_faces``): a
    neighbour along the face with the shorter distance is reached only that
    far, and the bound is on the longer one.
    """
    bound = None
    reach = 1.0 if chamfer else _reach(shape, edge)
    faces = geometry.adjacent_faces(shape, edge)
    shares = (1.0, 1.0)
    if isinstance(chamfer, tuple) and len(faces) == 2 and max(chamfer) > 0:
        shares = tuple(d / max(chamfer) for d in chamfer)
    for other in shape.Edges:
        if other.isSame(edge) or geometry.is_degenerate(other):
            continue
        if not geometry.shares_vertex(edge, other):
            continue
        if other.Curve.TypeId != "Part::GeomLine":
            continue
        if geometry.tangent_at_shared_vertex(edge, other):
            continue
        room = _room(shape, edge, other, faces, others)
        filleted = others is not None and any(o.isSame(other) for o in others)
        share = next((s for s, f in zip(shares, faces, strict=False)
                      if any(e.isSame(other) for e in f.Edges)), 1.0)
        limit = room / ((_corner_reach(edge, other) if filleted else reach) * share)
        bound = limit if bound is None else min(bound, limit)
    return bound


#: A crease turning less than this between two flats lets a fillet cross it.
_CROSSABLE = math.radians(45.0)


def _filleted_at(point, others, skip):
    """True when an edge being filleted (other than ``skip``) ends at ``point``."""
    if others is None:
        return True
    return any(not any(o.isSame(s) for s in skip)
               and any(point.distanceToPoint(w.Point) < 1e-7 for w in o.Vertexes)
               for o in others)


def _room(shape, edge, other, faces, others):
    """How far a fillet on ``edge`` can reach along the neighbour ``other``.

    Its length, or half when a fillet comes from its far end too; and on past
    that end along the next edge of the same outline while the face beyond is
    a shallow turn from this one and no fillet arrives there.
    """
    import Part

    total = 0.0
    seen = [edge]
    current, near = other, _shared_point(edge, other)
    face = next((f for f in faces if any(e.isSame(current) for e in f.Edges)), None)
    for _ in range(64):
        far = _far_point(current, near)
        if far is None:
            return total + current.Length
        seen.append(current)
        if _filleted_at(far, others, seen):
            return total + current.Length / 2.0
        total += current.Length
        if face is None:
            return total
        step = _next_flat(shape, current, far, face)
        if step is None:
            return total
        following, beyond = step
        if following.Curve.TypeId != "Part::GeomLine" or geometry.is_degenerate(following):
            return total
        try:
            turn = _normal(face, far).getAngle(_normal(beyond, far))
        except Part.OCCError:
            return total
        if turn >= _CROSSABLE:
            return total
        current, near, face = following, far, beyond
    return total


def _shared_point(a, b):
    for va in a.Vertexes:
        for vb in b.Vertexes:
            if va.Point.distanceToPoint(vb.Point) < 1e-7:
                return va.Point
    return None


def _far_point(edge, near):
    far = [v.Point for v in edge.Vertexes if v.Point.distanceToPoint(near) >= 1e-7]
    return far[0] if far else None


def _normal(face, point):
    u, v = face.Surface.parameter(point)
    return face.normalAt(u, v)


def _next_flat(shape, current, far, face):
    """The outline's next edge past ``far`` and the face it runs along.

    ``current`` lies between ``face`` (the one the fillet grows across) and a
    cap. The next edge of that cap at ``far`` bounds the face beyond the crease
    there, which is the face the fillet would cross onto.
    """
    caps = [f for f in geometry.adjacent_faces(shape, current) if not f.isSame(face)]
    if len(caps) != 1:
        return None
    cap = caps[0]
    following = [e for e in cap.Edges if not e.isSame(current)
                 and any(far.distanceToPoint(v.Point) < 1e-7 for v in e.Vertexes)]
    if len(following) != 1:
        return None
    beyond = [f for f in geometry.adjacent_faces(shape, following[0]) if not f.isSame(cap)]
    if len(beyond) != 1 or beyond[0].isSame(face):
        return None
    return following[0], beyond[0]


def _corner_reach(edge, other):
    """How far a fillet on ``edge`` takes of a filleted ``other``, per unit of radius.

    ``cot(b / 2)`` for edges meeting at angle ``b``, never more than 1.
    """
    point = _shared_point(edge, other)
    ends = [_far_point(e, point) for e in (edge, other)]
    if point is None or any(end is None for end in ends):
        return 1.0
    angle = (ends[0] - point).getAngle(ends[1] - point)
    return min(1.0, 1.0 / max(math.tan(angle / 2.0), 1e-9))


def _reach(shape, edge):
    """How far a fillet meets its faces from ``edge``, per unit of radius.

    ``cot(a / 2)`` for a wedge of angle ``a``, never more than the right
    angle's 1; and 1 when the angle cannot be measured.
    """
    angle = geometry.wedge_angle(shape, edge)
    if angle is None:
        return 1.0
    return min(1.0, 1.0 / max(math.tan(angle / 2.0), 1e-9))


def max_radius(shape, edge, others=None, chamfer=False):
    """The largest radius this edge can take before a crash becomes likely.

    This is the number a user actually needs when a fillet is refused, and the
    one stock FreeCAD never tells them. ``others`` are the edges filleted with
    it; leave it out for the cautious answer. ``chamfer``: the largest
    distance a chamfer on it can take instead.
    """
    bound = _neighbour_bound(shape, edge, others, chamfer)
    if bound is None:
        # A closed, isolated edge - a circle on a cylinder, say. Fall back to the
        # edge's own extent, which for a closed edge is a meaningful scale.
        return edge.Length / 4.0
    return bound


def check(shape, specs):
    """Screen a list of ``(edge, radius)`` pairs (or ``(edge, Chamfer(d))``).

    Returns ``(refusals, warnings)``. Only ``refusals`` should block a build;
    warnings mean "near the limit, attempt it and let validation decide".
    """
    refusals = []
    warnings = []
    others = [spec[0] for spec in specs]

    for index, spec in enumerate(specs):
        edge = spec[0]
        radius = geometry.largest(spec)
        chamfer = geometry.is_chamfer(spec)
        size = "distance" if chamfer else "radius"
        if geometry.smallest(spec) <= 0:
            refusals.append({
                "edge": index, "radius": radius, "max": None,
                "severity": REFUSE, "reason": "%s must be positive" % size,
            })
            continue

        limit = max_radius(shape, edge, others,
                           geometry.chamfer_faces(shape, edge, spec[1]) if chamfer else False)

        if radius > limit:
            refusals.append({
                "edge": index, "radius": radius, "max": limit, "severity": REFUSE,
                "reason": (
                    "%s %.3f exceeds the %.3f this edge can take, bounded by "
                    "the edges it meets" % (size, radius, limit)
                ),
            })
        elif radius > limit * _WARN_FRACTION:
            warnings.append({
                "edge": index, "radius": radius, "max": limit, "severity": WARN,
                "reason": (
                    "%s %.3f is within %.0f%% of this edge's %.3f limit"
                    % (size, radius, (1 - _WARN_FRACTION) * 100, limit)
                ),
            })

    return refusals, warnings


def equal_radius_adjacencies(shape, specs):
    """Pairs of touching edges given the same radius.

    OCCT blows up the vertex tolerance when adjacent fillets share a radius
    (#1701), so the solver has a strategy that defers these to a second pass.
    """
    pairs = []
    for i, spec_a in enumerate(specs):
        for j in range(i + 1, len(specs)):
            spec_b = specs[j]
            if any(abs(a - b) > 1e-9
                   for a, b in zip(geometry.radii(spec_a), geometry.radii(spec_b),
                                   strict=True)):
                continue
            if geometry.shares_vertex(spec_a[0], spec_b[0]):
                pairs.append((i, j))
    return pairs

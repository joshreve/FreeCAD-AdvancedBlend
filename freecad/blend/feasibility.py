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

from freecad.blend import geometry

#: Below this fraction of the hard limit, nothing is reported at all.
_WARN_FRACTION = 0.95

REFUSE = "refuse"
WARN = "warn"


def _neighbour_bound(shape, edge, others):
    """The tightest bound the edges meeting ``edge`` put on its radius.

    A fillet grows along each neighbour by about its radius, so a neighbour of
    length L allows L, or L / 2 when a fillet is also coming from its far end.
    ``others`` are the edges being filleted alongside; ``None`` means unknown,
    so every far end is assumed to be filleted.

    Three kinds of neighbour bound nothing and are skipped: a degenerate edge (a
    cone's apex, a sphere's pole); one that carries on tangentially, the next
    edge of a smooth chain, which the fillet runs along rather than into; and a
    curved one, along which "how far the fillet reaches" has no simple answer.
    Validation arbitrates those.
    """
    bound = None
    for other in shape.Edges:
        if other.isSame(edge) or geometry.is_degenerate(other):
            continue
        if not geometry.shares_vertex(edge, other):
            continue
        if other.Curve.TypeId != "Part::GeomLine":
            continue
        if geometry.tangent_at_shared_vertex(edge, other):
            continue
        far = [v for v in other.Vertexes
               if not any(v.Point.distanceToPoint(w.Point) < 1e-7 for w in edge.Vertexes)]
        shared_far = others is None or any(
            not o.isSame(edge) and not o.isSame(other)
            and any(f.Point.distanceToPoint(w.Point) < 1e-7 for f in far for w in o.Vertexes)
            for o in others
        )
        limit = other.Length / 2.0 if shared_far else other.Length
        bound = limit if bound is None else min(bound, limit)
    return bound


def max_radius(shape, edge, others=None):
    """The largest radius this edge can take before a crash becomes likely.

    This is the number a user actually needs when a fillet is refused, and the
    one stock FreeCAD never tells them. ``others`` are the edges filleted with
    it; leave it out for the cautious answer.
    """
    bound = _neighbour_bound(shape, edge, others)
    if bound is None:
        # A closed, isolated edge - a circle on a cylinder, say. Fall back to the
        # edge's own extent, which for a closed edge is a meaningful scale.
        return edge.Length / 4.0
    return bound


def check(shape, specs):
    """Screen a list of ``(edge, radius)`` pairs.

    Returns ``(refusals, warnings)``. Only ``refusals`` should block a build;
    warnings mean "near the limit, attempt it and let validation decide".
    """
    refusals = []
    warnings = []
    others = [spec[0] for spec in specs]

    for index, spec in enumerate(specs):
        edge = spec[0]
        radius = geometry.largest(spec)
        if geometry.smallest(spec) <= 0:
            refusals.append({
                "edge": index, "radius": radius, "max": None,
                "severity": REFUSE, "reason": "radius must be positive",
            })
            continue

        limit = max_radius(shape, edge, others)

        if radius > limit:
            refusals.append({
                "edge": index, "radius": radius, "max": limit, "severity": REFUSE,
                "reason": (
                    "radius %.3f exceeds the %.3f this edge can take, bounded by "
                    "the edges it meets" % (radius, limit)
                ),
            })
        elif radius > limit * _WARN_FRACTION:
            warnings.append({
                "edge": index, "radius": radius, "max": limit, "severity": WARN,
                "reason": (
                    "radius %.3f is within %.0f%% of this edge's %.3f limit"
                    % (radius, (1 - _WARN_FRACTION) * 100, limit)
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

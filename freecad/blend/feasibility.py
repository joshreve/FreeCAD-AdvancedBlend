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

#: Below this fraction of the hard limit, nothing is reported at all.
_WARN_FRACTION = 0.95

REFUSE = "refuse"
WARN = "warn"


def _shortest_adjacent_edge(shape, edge):
    """Length of the shortest edge sharing a vertex with ``edge``.

    This is the direction a fillet actually grows into, so it is the bound that
    matters.
    """
    vertex_points = [v.Point for v in edge.Vertexes]
    shortest = None
    for other in shape.Edges:
        if other.isSame(edge):
            continue
        for vertex in other.Vertexes:
            if any(vertex.Point.distanceToPoint(p) < 1e-7 for p in vertex_points):
                length = other.Length
                shortest = length if shortest is None else min(shortest, length)
                break
    return shortest


def max_radius(shape, edge):
    """The largest radius this edge can take before a crash becomes likely.

    This is the number a user actually needs when a fillet is refused, and the
    one stock FreeCAD never tells them.
    """
    neighbour = _shortest_adjacent_edge(shape, edge)
    if neighbour is None:
        # A closed, isolated edge - a circle on a cylinder, say. Fall back to the
        # edge's own extent, which for a closed edge is a meaningful scale.
        return edge.Length / 4.0
    return neighbour / 2.0


def check(shape, specs):
    """Screen a list of ``(edge, radius)`` pairs.

    Returns ``(refusals, warnings)``. Only ``refusals`` should block a build;
    warnings mean "near the limit, attempt it and let validation decide".
    """
    refusals = []
    warnings = []

    for index, (edge, radius) in enumerate(specs):
        if radius <= 0:
            refusals.append({
                "edge": index, "radius": radius, "max": None,
                "severity": REFUSE, "reason": "radius must be positive",
            })
            continue

        limit = max_radius(shape, edge)

        if radius > limit:
            refusals.append({
                "edge": index, "radius": radius, "max": limit, "severity": REFUSE,
                "reason": (
                    "radius %.3f exceeds the %.3f this edge can take, bounded by "
                    "its shortest adjacent edge" % (radius, limit)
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
    for i, (edge_a, radius_a) in enumerate(specs):
        points_a = [v.Point for v in edge_a.Vertexes]
        for j in range(i + 1, len(specs)):
            edge_b, radius_b = specs[j]
            if abs(radius_a - radius_b) > 1e-9:
                continue
            if any(
                vb.Point.distanceToPoint(pa) < 1e-7
                for vb in edge_b.Vertexes
                for pa in points_a
            ):
                pairs.append((i, j))
    return pairs

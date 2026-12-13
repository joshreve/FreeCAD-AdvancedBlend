"""Feasibility must bound radius by the right geometry.

The first draft bounded by the edge's own length and the part's bounding box,
which refused three cases stock FreeCAD builds correctly. A fillet expands
perpendicular to its edge, so the adjacent edges are what constrain it.
"""
import pytest


def test_bound_comes_from_adjacent_edges_not_edge_length():
    """A 2mm fillet on a 1.5mm-long edge of a thin plate is legitimate."""
    import Part

    from freecad.blend import feasibility

    plate = Part.makeBox(50, 50, 1.5)
    vertical = [
        e for e in plate.Edges
        if abs(e.Vertexes[0].Point.x - e.Vertexes[-1].Point.x) < 1e-7
        and abs(e.Vertexes[0].Point.y - e.Vertexes[-1].Point.y) < 1e-7
        and e.Length > 1e-7
    ]
    edge = vertical[0]

    assert edge.Length == pytest.approx(1.5)
    # Bounded by the 50mm plan edges, not the 1.5mm thickness.
    assert feasibility.max_radius(plate, edge) == pytest.approx(25.0)

    refusals, _ = feasibility.check(plate, [(e, 2.0) for e in vertical])
    assert refusals == []


def test_genuinely_oversized_radius_is_refused():
    import Part

    from freecad.blend import feasibility

    box = Part.makeBox(10, 10, 10)
    refusals, _ = feasibility.check(box, [(e, 6.0) for e in box.Edges])

    assert refusals
    first = refusals[0]
    assert first["severity"] == feasibility.REFUSE
    # It must report the usable radius, which is what the user needs.
    assert first["max"] == pytest.approx(5.0)
    assert "exceeds" in first["reason"]


def test_near_limit_radius_warns_but_does_not_refuse():
    import Part

    from freecad.blend import feasibility

    box = Part.makeBox(10, 10, 10)
    refusals, warnings = feasibility.check(box, [(box.Edges[0], 4.99)])

    assert refusals == []
    assert warnings and warnings[0]["severity"] == feasibility.WARN


def test_nonpositive_radius_is_refused():
    import Part

    from freecad.blend import feasibility

    box = Part.makeBox(10, 10, 10)
    refusals, _ = feasibility.check(box, [(box.Edges[0], 0.0)])
    assert refusals and "positive" in refusals[0]["reason"]


def test_equal_radius_adjacencies_are_detected():
    import Part

    from freecad.blend import feasibility

    box = Part.makeBox(10, 10, 10)
    pairs = feasibility.equal_radius_adjacencies(box, [(e, 2.0) for e in box.Edges])
    assert pairs, "every box edge touches another at the same radius"

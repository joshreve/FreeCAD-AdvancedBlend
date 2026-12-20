# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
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
    refusals, warnings = feasibility.check(box, [(e, 4.99) for e in box.Edges])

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


def test_a_neighbour_free_at_its_far_end_allows_its_full_length():
    """Top edges of a 5 mm slab take r=3: nothing comes up from the bottom."""
    import Part

    from freecad.blend import feasibility

    slab = Part.makeBox(20, 20, 5)
    top = [e for e in slab.Edges
           if abs(e.BoundBox.ZMin - 5) < 1e-6 and abs(e.BoundBox.ZMax - 5) < 1e-6]
    assert feasibility.max_radius(slab, top[0], top) == pytest.approx(5.0)
    # Not knowing what else is filleted, it stays cautious.
    assert feasibility.max_radius(slab, top[0]) == pytest.approx(2.5)
    assert feasibility.check(slab, [(e, 3.0) for e in top])[0] == []


def test_the_next_edge_of_a_smooth_chain_bounds_nothing():
    """A rounded rectangle's arcs carry the top edges on; they are not grown into."""
    import Part

    from freecad.blend import feasibility, geometry

    slab = Part.makeBox(20, 20, 5)
    upright = [e for e in slab.Edges if abs(e.BoundBox.ZMax - e.BoundBox.ZMin - 5) < 1e-6]
    rounded = slab.makeFillet(3.0, upright)
    top = [e for e in rounded.Edges
           if abs(e.BoundBox.ZMin - 5) < 1e-6 and abs(e.BoundBox.ZMax - 5) < 1e-6]
    line = next(e for e in top if e.Curve.TypeId == "Part::GeomLine")
    arcs = [e for e in top if e.Curve.TypeId == "Part::GeomCircle"
            and geometry.shares_vertex(e, line)]

    assert len(arcs) == 2
    assert all(geometry.tangent_at_shared_vertex(line, arc) for arc in arcs)
    assert feasibility.check(rounded, [(e, 2.4) for e in top])[0] == []


def test_degenerate_neighbours_are_ignored():
    """The apex of a cone is a zero-length edge, not a zero-radius limit."""
    import Part

    from freecad.blend import feasibility

    cone = Part.makeCone(5, 0, 10)
    assert feasibility.check(cone, [(e, 1.0) for e in cone.Edges])[0] == []


def _case(name):
    from corpus import cases

    return cases.build(name)[:2]


@pytest.mark.parametrize("name", [
    "faceted-arch-creases", "faceted-arch-one-crease", "polygon-top-outline",
    "polygon-top-outline-large", "polygon48-top-outline", "roof-eave",
])
def test_flats_not_square_to_the_fillet_give_it_more_room(name):
    """Stock builds every one of these; bounding by the flats' widths refused them."""
    from freecad.blend import feasibility

    shape, specs = _case(name)
    assert feasibility.check(shape, specs)[0] == []


def test_a_shallow_crease_takes_a_fifth_of_the_radius():
    """An arch of 1.56 mm flats creased 22.5 degrees, every crease filleted."""
    import math

    from freecad.blend import feasibility

    shape, specs = _case("faceted-arch-creases")
    width = 2 * 4 * math.sin(math.pi / 16)
    edges = [spec[0] for spec in specs]
    expected = (width / 2) / math.tan(math.radians(22.5) / 2)
    assert feasibility.max_radius(shape, edges[3], edges) == pytest.approx(expected, rel=1e-6)


def test_a_fillet_crosses_shallow_creases_but_not_a_chamfers():
    """A roof's 15 degree creases are crossed; a chamfer's 45 degree one is not."""
    import math

    from freecad.blend import feasibility

    shape, specs = _case("chamfer-lower-edge-oversized")
    edge = specs[0][0]
    # The 1.41 mm chamfer, met 0.41 of the radius away: bounded there, at 3.41.
    assert feasibility.max_radius(shape, edge, [edge]) == pytest.approx(
        math.sqrt(2) / math.tan(math.radians(22.5)), rel=1e-6)
    assert feasibility.check(shape, specs)[0]


def test_a_point_sharper_than_a_right_angle_is_bounded_as_before():
    """Not tightened by the geometry: stock builds a star's points at 1."""
    from freecad.blend import feasibility

    shape, specs = _case("star-points")
    assert feasibility.check(shape, specs)[0] == []


def test_a_chamfer_meets_each_face_its_distance_away():
    """At the arch's shallow creases a fillet meets each flat a fifth of its
    radius away; a chamfer, its whole distance: half a flat each, when every
    crease is chamfered."""
    import math

    from freecad.blend import feasibility, geometry

    shape, specs = _case("faceted-arch-creases")
    edges = [spec[0] for spec in specs]
    width = 2 * 4 * math.sin(math.pi / 16)
    assert feasibility.max_radius(shape, edges[3], edges, chamfer=True) == pytest.approx(
        width / 2, rel=1e-6)
    refusals, _ = feasibility.check(shape, [(e, geometry.Chamfer(1.0)) for e in edges])
    assert refusals and refusals[0]["reason"].startswith("distance 1.000 exceeds")


def test_a_chamfer_runs_on_over_a_shallow_crease():
    """Stock chamfers a roof's eave at 4, past its 1.6 mm first flat."""
    from freecad.blend import feasibility, geometry

    shape, specs = _case("roof-eave")
    chamfers = [(spec[0], geometry.Chamfer(4.0)) for spec in specs]
    assert feasibility.check(shape, chamfers)[0] == []


def test_a_chamfer_spec_reads_as_its_distance():
    from freecad.blend import geometry

    spec = (None, geometry.Chamfer(2.5))
    assert geometry.is_chamfer(spec) and not geometry.is_law(spec)
    assert geometry.radii(spec) == (2.5, 2.5)
    assert geometry.largest(spec) == geometry.smallest(spec) == 2.5

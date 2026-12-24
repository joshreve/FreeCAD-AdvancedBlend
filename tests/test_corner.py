# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Corner patches: surface-built blends that meet at a vertex."""
import pytest


def _box_corner():
    import FreeCAD
    import Part

    box = Part.makeBox(10, 10, 10)
    v = FreeCAD.Vector(10, 10, 10)
    edges = [e for e in box.Edges if any(x.Point.distanceToPoint(v) < 1e-7 for x in e.Vertexes)]
    return box, edges


def _clean(shape):
    shape.check(True)  # raises on any BOP fault
    return shape.isValid() and len(shape.Solids) == 1


def test_a_constant_corner_matches_occts_rolling_ball():
    from freecad.blend import surface

    box, edges = _box_corner()
    result = surface.surface_built(box, [(e, 2.0) for e in edges])
    assert _clean(result)
    assert result.Volume == pytest.approx(box.makeFillet(2.0, edges).Volume, rel=1e-4)


def test_the_patch_is_tangent_to_the_blends_it_meets():
    from freecad.blend import surface

    box, edges = _box_corner()
    result = surface.surface_built(box, [(e, 2.0) for e in edges])
    patch = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
    assert len(patch) == 1
    for edge in patch[0].Edges:
        other = next(f for f in result.ancestorsOfType(edge, type(patch[0]))
                     if not f.isSame(patch[0]))
        middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
        n1 = patch[0].normalAt(*patch[0].Surface.parameter(middle))
        n2 = other.normalAt(*other.Surface.parameter(middle))
        assert n1.getAngle(n2) < 1e-3  # radians


def test_every_edge_of_a_box():
    import Part

    from freecad.blend import surface
    box = Part.makeBox(10, 10, 10)
    result = surface.surface_built(box, [(e, 2.0) for e in box.Edges])
    assert _clean(result)
    assert result.Volume == pytest.approx(box.makeFillet(2.0, box.Edges).Volume, rel=1e-3)


def test_patch_edges_get_only_the_tolerance_they_need():
    from freecad.blend import corner, surface

    box, edges = _box_corner()
    result = surface.surface_built(box, [(e, 2.0) for e in edges])
    assert max(e.Tolerance for e in result.Edges) <= corner.MAX_TOLERANCE
    far = [e for e in result.Edges if e.BoundBox.XMax < 5]
    assert far and max(e.Tolerance for e in far) < 1e-6


def test_a_corner_with_an_unblended_edge_is_not_patched():
    from freecad.blend import surface

    box, edges = _box_corner()
    reason = surface.applicable(box, [(e, 2.0) for e in edges[:2]])
    assert reason and "unblended" in reason


def test_a_g2_box_has_patched_corners():
    import Part

    from freecad.blend import surface
    from freecad.blend.geometry import G2, Law

    box = Part.makeBox(10, 10, 10)
    result = surface.surface_built(box, [(e, Law([(0, 2.0)], G2)) for e in box.Edges])
    assert _clean(result)
    assert len([f for f in result.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]) >= 8
    # Their edges need no more tolerance than OCCT's own fillets (~1e-5 to
    # 1e-4); at degree 3 a G2 corner needed 1e-3, the cap.
    assert max(e.Tolerance for e in result.Edges) < 1e-4


def _part_fillet(shape, specs):
    import FreeCAD

    doc = FreeCAD.newDocument("corner")
    try:
        base = doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        fillet = doc.addObject("Part::Fillet", "Fillet")
        fillet.Base = base
        fillet.Edges = [(next(k for k, c in enumerate(shape.Edges, 1) if c.isSame(e)), r, r)
                        for e, r in specs]
        doc.recompute()
        return fillet.Shape.copy()
    finally:
        FreeCAD.closeDocument(doc.Name)


@pytest.mark.parametrize("radii", [(1.0, 2.0, 3.0), (2.0, 2.0, 1.0), (0.5, 3.0, 1.5)])
def test_a_corner_of_different_sizes_is_patched(radii):
    """Each blend ends on the plane through its two crossings, slanted where
    its neighbours differ: BOP clean, within half a cubic mm of OCCT's
    corner (another shape: OCCT's own corner fill), the same away from it."""
    import FreeCAD
    import Part

    from freecad.blend import corner, surface

    box, edges = _box_corner()
    specs = list(zip(edges, radii, strict=True))
    result = surface.surface_built(box, specs)
    assert _clean(result)
    assert max(e.Tolerance for e in result.Edges) <= corner.MAX_TOLERANCE
    stock = _part_fillet(box, specs)
    assert result.Volume == pytest.approx(stock.Volume, abs=0.5)
    away = box.cut(Part.makeBox(4, 4, 4, FreeCAD.Vector(6, 6, 6)))
    assert result.common(away).Volume == pytest.approx(stock.common(away).Volume, abs=1e-6)


def test_a_box_with_edges_of_three_sizes_is_patched_at_every_corner():
    import Part

    from freecad.blend import surface
    from freecad.blend.geometry import G2, Law

    box = Part.makeBox(10, 10, 10)
    sizes = (1.0, 2.0, 3.0)
    specs = [(e, sizes[k % 3]) for k, e in enumerate(box.Edges)]
    result = surface.surface_built(box, specs)
    assert _clean(result)
    assert result.Volume == pytest.approx(_part_fillet(box, specs).Volume, abs=2.0)
    assert _clean(surface.surface_built(box, [(e, Law([(0, r)], G2)) for e, r in specs]))


def test_an_inside_corner_of_different_sizes_is_patched():
    import FreeCAD
    import Part

    from freecad.blend import surface

    room = Part.makeBox(20, 20, 20).cut(Part.makeBox(10, 10, 10, FreeCAD.Vector(10, 10, 10)))
    v = FreeCAD.Vector(10, 10, 10)
    edges = [e for e in room.Edges if any(x.Point.distanceToPoint(v) < 1e-7 for x in e.Vertexes)]
    specs = list(zip(edges, (1.0, 2.0, 3.0), strict=True))
    result = surface.surface_built(room, specs)
    assert _clean(result)
    assert result.Volume == pytest.approx(_part_fillet(room, specs).Volume, abs=0.5)


def test_a_corner_that_is_not_square_is_patched():
    """A prism's 37-degree corner, three sizes: the setbacks and crossings
    at the faces' own angles."""
    import FreeCAD
    import Part

    from freecad.blend import surface

    points = [FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(12, 0, 0), FreeCAD.Vector(4, 9, 0)]
    prism = Part.Face(Part.makePolygon(points + points[:1])).extrude(FreeCAD.Vector(0, 0, 8))
    top = FreeCAD.Vector(12, 0, 8)
    edges = [e for e in prism.Edges
             if any(x.Point.distanceToPoint(top) < 1e-7 for x in e.Vertexes)]
    specs = list(zip(edges, (0.8, 1.2, 1.6), strict=True))
    result = surface.surface_built(prism, specs)
    assert _clean(result)
    assert result.Volume == pytest.approx(_part_fillet(prism, specs).Volume, abs=0.5)


@pytest.mark.parametrize("points, section", [
    ([(0, 2.0), (0.5, 3.0), (1, 2.0)], "circular"),  # even at the corner
    ([(0, 1.0), (1, 2.5)], "circular"),
    ([(0, 0.5), (1, 4.0)], "circular"),
    ([(0, 1.0), (1, 2.5)], "g2"),
])
def test_a_law_into_a_corner_is_patched(points, section):
    """Each end curve given as its loft's own edge (a copy, with no curve
    on the loft, was an access violation in ``MakeFilling``)."""
    from freecad.blend import corner, surface
    from freecad.blend.geometry import Law

    box, edges = _box_corner()
    result = surface.surface_built(box, [(e, Law(points, section)) for e in edges])
    assert _clean(result)
    assert max(e.Tolerance for e in result.Edges) <= corner.MAX_TOLERANCE


def test_a_box_of_ramps_lies_between_its_extremes():
    """Every edge 1 to 2: ends of different sizes at every corner, slanted,
    their crossings settled where each law is."""
    import Part

    from freecad.blend import surface
    from freecad.blend.geometry import Law

    box = Part.makeBox(10, 10, 10)
    result = surface.surface_built(box, [(e, Law([(0, 1.0), (1, 2.0)])) for e in box.Edges])
    assert _clean(result)
    assert box.makeFillet(2.0, box.Edges).Volume < result.Volume \
        < box.makeFillet(1.0, box.Edges).Volume


def test_a_law_into_an_inside_corner_is_patched():
    import FreeCAD
    import Part

    from freecad.blend import surface
    from freecad.blend.geometry import Law

    room = Part.makeBox(20, 20, 20).cut(Part.makeBox(10, 10, 10, FreeCAD.Vector(10, 10, 10)))
    v = FreeCAD.Vector(10, 10, 10)
    edges = [e for e in room.Edges if any(x.Point.distanceToPoint(v) < 1e-7 for x in e.Vertexes)]
    assert _clean(surface.surface_built(room, [(e, Law([(0, 1.0), (1, 2.5)])) for e in edges]))

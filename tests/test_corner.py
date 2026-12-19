# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Corner patches: surface-built blends that meet at a vertex."""
import pytest


def _box_corner():
    import Part

    import FreeCAD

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


@pytest.mark.parametrize("radii, why", [
    ((1.0, 2.0, 3.0), "differ in size"),
])
def test_corners_out_of_scope_are_refused_before_building(radii, why):
    from freecad.blend import surface

    box, edges = _box_corner()
    reason = surface.applicable(box, [(e, r) for e, r in zip(edges, radii, strict=True)])
    assert reason and why in reason


def test_a_law_into_a_corner_never_reaches_makefilling():
    from freecad.blend import surface
    from freecad.blend.geometry import Law

    box, edges = _box_corner()
    reason = surface.applicable(box, [(e, Law([(0, 1.0), (1, 2.0)])) for e in edges])
    assert reason and "radius law" in reason

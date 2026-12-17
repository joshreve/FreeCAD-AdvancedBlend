"""Surface-built blends: radius laws and G2 sections, beside OCCT's own."""
import math

import pytest


def _box_edge():
    import Part

    box = Part.makeBox(20, 10, 10)
    return box, box.Edges[0]


def _pocket_floor():
    import Part

    import FreeCAD

    pocket = Part.makeBox(30, 30, 10).cut(Part.makeBox(10, 10, 5, FreeCAD.Vector(10, 10, 5)))
    floor = [e for e in pocket.Edges
             if abs(e.BoundBox.ZMin - 5) < 1e-6 and abs(e.BoundBox.ZMax - 5) < 1e-6]
    return pocket, floor[0]


def test_law_interpolates_through_its_points_without_overshoot():
    from freecad.blend.geometry import Law

    law = Law([(0, 1), (0.5, 3), (1, 1)])
    assert law.at(0) == pytest.approx(1)
    assert law.at(0.5) == pytest.approx(3)
    assert law.at(1) == pytest.approx(1)
    assert all(1 - 1e-9 <= law.at(i / 100) <= 3 + 1e-9 for i in range(101))
    assert law.largest == 3 and law.smallest == 1


def test_law_parses_and_formats():
    from freecad.blend.geometry import G2, Law

    law = Law.parse("0:1, 0.5:2.5, 1:1", G2)
    assert law.points == [(0, 1), (0.5, 2.5), (1, 1)] and law.section == G2
    assert Law.parse(law.format(), G2) == law
    assert Law.parse("  ") is None


@pytest.mark.parametrize("build", [_box_edge, _pocket_floor], ids=["convex", "concave"])
def test_circular_constant_matches_occt(build):
    from freecad.blend import surface
    from freecad.blend.geometry import Law

    shape, edge = build()
    ours = surface.blend_edge(shape, edge, Law([(0, 2.0)]))
    occt = shape.makeFillet(2.0, [edge])
    assert ours.isValid()
    assert ours.Volume == pytest.approx(occt.Volume, abs=1e-3)


def test_g2_section_is_curvature_continuous_where_it_meets_the_face():
    """A circular fillet jumps from curvature 1/r to 0 at the face; G2 does not."""
    import Part

    from freecad.blend import surface
    from freecad.blend.geometry import G2, Law

    shape, edge = _box_edge()
    result = surface.blend_edge(shape, edge, Law([(0, 2.0)], G2))
    assert result.isValid()
    blend_faces = [f for f in result.Faces if f.Surface.TypeId != "Part::GeomPlane"]
    assert len(blend_faces) == 1
    face = blend_faces[0]
    u0, u1, v0, v1 = face.ParameterRange
    mid_v = (v0 + v1) / 2
    for u in (u0, u1):
        curvatures = face.curvatureAt(u, mid_v)
        assert max(abs(c) for c in curvatures) < 1e-6
    assert max(abs(c) for c in face.curvatureAt((u0 + u1) / 2, mid_v)) > 0.1
    assert isinstance(face.Surface, (Part.BSplineSurface, Part.BezierSurface))


def test_a_radius_law_through_the_solver():
    from freecad.blend import strategies
    from freecad.blend.geometry import Law

    shape, edge = _box_edge()
    law = Law([(0, 1.0), (0.5, 3.0), (1, 1.0)])
    result, attempts = strategies.solve(shape, [(edge, law)])

    assert result is not None, strategies.explain(attempts)
    assert attempts[-1].name == "surface_built"
    assert all(a.detail == "not applicable" for a in attempts[:-1])
    lo = shape.makeFillet(1.0, [edge]).Volume
    hi = shape.makeFillet(3.0, [edge]).Volume
    assert hi < result.Volume < lo


def test_a_law_out_of_scope_says_why():
    import Part

    from freecad.blend import strategies
    from freecad.blend.geometry import Law

    cylinder = Part.makeCylinder(5, 10)
    rim = [e for e in cylinder.Edges if e.Curve.TypeId == "Part::GeomCircle"][0]
    result, attempts = strategies.solve(cylinder, [(rim, Law([(0, 1), (1, 2)]))])

    assert result is None
    assert "not straight" in strategies.explain(attempts)


def test_meeting_edges_of_different_sizes_are_left_to_occt():
    import Part

    from freecad.blend import surface

    box = Part.makeBox(10, 10, 10)
    specs = [(e, 1.0 + (i % 2)) for i, e in enumerate(box.Edges)]
    assert "corner patch" in surface.applicable(box, specs)
    assert surface.surface_built(box, specs) is None


def test_law_volume_lies_between_its_extremes_on_a_concave_edge():
    from freecad.blend import surface
    from freecad.blend.geometry import Law

    shape, edge = _pocket_floor()
    result = surface.blend_edge(shape, edge, Law([(0, 1.0), (1, 3.0)]))
    assert result.isValid()
    small = shape.makeFillet(1.0, [edge]).Volume
    large = shape.makeFillet(3.0, [edge]).Volume
    assert small < result.Volume < large
    assert math.isfinite(result.Volume)

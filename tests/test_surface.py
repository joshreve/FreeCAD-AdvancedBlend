# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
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
    """Round a closed edge, a law must come back to the size it started at."""
    import Part

    from freecad.blend import strategies
    from freecad.blend.geometry import Law

    cylinder = Part.makeCylinder(5, 10)
    rim = [e for e in cylinder.Edges if e.Curve.TypeId == "Part::GeomCircle"][0]
    result, attempts = strategies.solve(cylinder, [(rim, Law([(0, 1), (1, 2)]))])

    assert result is None
    assert "ends at a different size" in strategies.explain(attempts)


# --- Curved edges: swept --------------------------------------------------------


def _rims(shape, z=None):
    return [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomCircle"
            and (z is None or abs(e.BoundBox.ZMin - z) < 1e-9 and abs(e.BoundBox.ZMax - z) < 1e-9)]


def _cylinder():
    import Part

    return Part.makeCylinder(5, 20)


def _boss():
    import Part

    import FreeCAD

    return Part.makeBox(20, 20, 5).fuse(
        Part.makeCylinder(4, 10, FreeCAD.Vector(10, 10, 5))).removeSplitter()


def _frustum():
    import Part

    return Part.makeCone(5, 2, 10)


@pytest.mark.parametrize("build, z, radius", [
    (_cylinder, None, 1.5), (_boss, 5, 2.0), (_frustum, None, 1.5)],
    ids=["cylinder-rims", "boss-root-concave", "frustum-rims"])
def test_a_swept_constant_blend_matches_occt(build, z, radius):
    """On a circle between faces straight across it, the swept blend is the
    rolling ball's: OCCT's volume to the fourth decimal (measured 1e-4)."""
    from freecad.blend import surface, validate

    shape = build()
    rims = _rims(shape, z)
    ours = surface.surface_built(shape, [(e, radius) for e in rims])
    assert validate.validate(ours, shape).ok
    assert ours.Volume == pytest.approx(shape.makeFillet(radius, rims).Volume, abs=1e-3)


@pytest.mark.parametrize("build, z, section", [
    (_cylinder, None, "circular"), (_cylinder, None, "g2"), (_boss, 5, "circular"),
    (_frustum, None, "circular")],
    ids=["cylinder", "cylinder-g2", "boss-root-concave", "frustum"])
def test_a_law_round_a_circle(build, z, section):
    from freecad.blend import strategies
    from freecad.blend.geometry import Law

    shape = build()
    rim = _rims(shape, z)[0]
    law = Law([(0, 1.0), (0.5, 2.0), (1, 1.0)], section)
    result, attempts = strategies.solve(shape, [(rim, law)])

    assert result is not None, strategies.explain(attempts)
    assert attempts[-1].name == "surface_built"
    if section == "circular":
        small = shape.makeFillet(1.0, [rim]).Volume
        large = shape.makeFillet(2.0, [rim]).Volume
        assert min(small, large) < result.Volume < max(small, large)


@pytest.mark.parametrize("where", ["top", "bottom", "boss-root"])
@pytest.mark.parametrize("law", [
    [(0, 0.5), (0.5, 1.0), (1, 0.5)],
    [(0, 0.5), (0.3, 1.5), (0.7, 0.8), (1, 0.5)],
    [(0, 0.4), (0.25, 1.2), (0.5, 0.6), (0.75, 1.2), (1, 0.4)],
], ids=["swell", "uneven", "wavy"])
@pytest.mark.parametrize("section", ["circular", "g2"])
def test_a_law_round_a_smooth_spline_outline(where, law, section):
    """Sewn in, not cut: a cut along a B-spline with a circular law came back
    in kinked pieces or left the wedge behind (3 of 15 built)."""
    import Part

    import FreeCAD
    from freecad.blend import surface, validate
    from freecad.blend.geometry import Law

    curve = Part.BSplineCurve()
    curve.interpolate([FreeCAD.Vector(*p) for p in
                       [(0, 0, 0), (20, -3, 0), (30, 8, 0), (10, 15, 0), (-5, 8, 0)]],
                      PeriodicFlag=True)
    outline = Part.Face(Part.Wire(curve.toShape()))
    if where == "boss-root":
        shape = Part.makeBox(60, 40, 4, FreeCAD.Vector(-15, -15, -4)).fuse(
            outline.extrude(FreeCAD.Vector(0, 0, 6))).removeSplitter()
        z = 0
    else:
        shape = outline.extrude(FreeCAD.Vector(0, 0, 5))
        z = 5 if where == "top" else 0
    edge = [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomBSplineCurve"
            and abs(e.BoundBox.ZMin - z) < 1e-6 and abs(e.BoundBox.ZMax - z) < 1e-6][0]
    result = surface.surface_built(shape, [(edge, Law(law, section))])
    assert validate.validate(result, shape).ok
    if where == "boss-root":
        assert result.Volume > shape.Volume
    else:
        assert result.Volume < shape.Volume
    assert max(e.Tolerance for e in result.Edges) < 1e-5


def _wavy(where):
    """An open spline edge: a wavy wall's top or foot (convex, ending on end
    walls 46 degrees off square), or a wavy rib's root on a plate (concave)."""
    import Part

    import FreeCAD

    v = FreeCAD.Vector
    curve = Part.BSplineCurve()
    curve.interpolate([v(0, 0, 0), v(10, 3, 0), v(20, -2, 0), v(30, 0, 0)])
    if where == "rib-root":
        outline = Part.Wire([curve.toShape(), Part.LineSegment(v(30, 0, 0), v(30, -6, 0)).toShape(),
                             Part.LineSegment(v(30, -6, 0), v(0, -6, 0)).toShape(),
                             Part.LineSegment(v(0, -6, 0), v(0, 0, 0)).toShape()])
        shape = Part.Face(outline).extrude(v(0, 0, 6)).fuse(
            Part.makeBox(30, 30, 3, v(0, -15, -3))).removeSplitter()
        z = 0
    else:
        outline = Part.Wire([curve.toShape(), Part.LineSegment(v(30, 0, 0), v(30, 20, 0)).toShape(),
                             Part.LineSegment(v(30, 20, 0), v(0, 20, 0)).toShape(),
                             Part.LineSegment(v(0, 20, 0), v(0, 0, 0)).toShape()])
        shape = Part.Face(outline).extrude(v(0, 0, 8))
        z = 8 if where == "top" else 0
    edge = [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomBSplineCurve"
            and abs(e.BoundBox.ZMin - z) < 1e-6 and abs(e.BoundBox.ZMax - z) < 1e-6][0]
    return shape, edge


@pytest.mark.parametrize("where", ["top", "foot", "rib-root"])
@pytest.mark.parametrize("law", [
    [(0, 1.0)], [(0, 0.5), (1, 1.2)], [(0, 0.5), (0.3, 1.5), (0.7, 0.8), (1, 0.5)],
], ids=["constant", "ramp", "uneven"])
@pytest.mark.parametrize("section", ["circular", "g2"])
def test_a_law_along_an_open_spline_edge(where, law, section):
    """Swept past its ends, trimmed at the end walls, sewn in."""
    from freecad.blend import surface, validate
    from freecad.blend.geometry import Law

    shape, edge = _wavy(where)
    result = surface.surface_built(shape, [(edge, Law(law, section))])
    assert validate.validate(result, shape).ok
    assert (result.Volume > shape.Volume) == (where == "rib-root")


@pytest.mark.parametrize("where", ["top", "foot", "rib-root"])
def test_an_open_spline_edge_ends_on_its_walls_as_occt_does(where):
    from freecad.blend import surface
    from freecad.blend.geometry import Law

    shape, edge = _wavy(where)
    result = surface.surface_built(shape, [(edge, Law([(0, 1.0)]))])
    stock = shape.makeFillet(1.0, [edge])
    assert result.Volume == pytest.approx(stock.Volume, abs=1e-3)
    assert len(result.Faces) <= len(stock.Faces) + 1  # the swept blend's 3 pieces


@pytest.mark.parametrize("lean", [0, 2, 5, -5, -12])
@pytest.mark.parametrize("kind", ["convex", "concave"])
def test_a_straight_edge_ends_on_leaning_walls_as_occt_does(lean, kind):
    """A straight edge's wedge ends square to it: on walls that lean, cut in,
    it left a sliver standing (or a lump, concave). Swept past and trimmed, it
    ends on the walls."""
    import Part

    import FreeCAD
    from freecad.blend import surface, validate
    from freecad.blend.geometry import Law

    v = FreeCAD.Vector
    outline = Part.makePolygon([v(0, 0, 0), v(30, 0, 0), v(30 - lean, 20, 0), v(lean, 20, 0),
                                v(0, 0, 0)])
    shape = Part.Face(outline).extrude(v(0, 0, 8))
    if kind == "concave":
        shape = shape.fuse(Part.makeBox(60, 60, 3, v(-15, -20, -3))).removeSplitter()
    z = 8 if kind == "convex" else 0
    edge = [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomLine" and e.Length > 29
            and e.BoundBox.YMin > -1e-9 and e.BoundBox.YMax < 1e-9
            and abs(e.BoundBox.ZMin - z) < 1e-9 and abs(e.BoundBox.ZMax - z) < 1e-9][0]
    result = surface.surface_built(shape, [(edge, Law([(0, 1.0)]))])
    stock = shape.makeFillet(1.0, [edge])
    assert validate.validate(result, shape).ok
    assert result.Volume == pytest.approx(stock.Volume, abs=1e-3)
    assert len(result.Faces) == len(stock.Faces)


def _ending(case):
    """Edges ending where #22 left them square: on a curved wall (a taller
    boss; a round end), on two walls (a point, a dent), on one wall a fuse
    left in two faces. Returns the shape and the edge."""
    import Part

    import FreeCAD

    v = FreeCAD.Vector
    kind = "concave" if case.endswith("-concave") else "convex"

    def line(shape, z, y, longer):
        return [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomLine"
                and e.Length > longer and all(abs(getattr(e.BoundBox, k) - val) < 1e-6
                                              for k, val in (("ZMin", z), ("ZMax", z),
                                                             ("YMin", y), ("YMax", y)))][0]

    def solid(polygons):
        shell = Part.Shell([Part.Face(Part.makePolygon(p + [p[0]])) for p in polygons])
        made = Part.Solid(shell)
        if made.Volume < 0:
            made.reverse()
        return made

    if case.startswith("boss"):
        shape = Part.makeBox(40, 40, 3).fuse([Part.makeBox(16, 2, 8, v(0, 19, 3)),
                                              Part.makeCylinder(6, 15, v(20, 20, 3))])
        shape = shape.removeSplitter()
        return shape, line(shape, 11 if kind == "convex" else 3, 19, 5)
    if case.startswith("round"):
        shape = Part.makeBox(20, 10, 8).fuse(Part.makeCylinder(8, 8, v(20, 5, 0)))
        if kind == "concave":
            shape = shape.fuse(Part.makeBox(50, 40, 3, v(-10, -15, -3)))
        shape = shape.removeSplitter()
        return shape, line(shape, 8 if kind == "convex" else 0, 0, 5)
    a, b, c, d = v(0, 0, 0), v(20, 0, 0), v(20, 10, 0), v(0, 10, 0)
    up = v(0, 0, 8)
    if case.startswith("split"):
        b, c = v(30, 0, 0), v(25, 20, 0)
        d = v(5, 20, 0)
        A, B, C, D = a + up, b + up, c + up, d + up
        shape = solid([[a, d, c, b], [A, B, C, D], [a, b, B, A], [c, d, D, C], [d, a, A, D],
                       [b, c, B], [c, C, B]])
        if kind == "concave":
            shape = shape.fuse(Part.makeBox(60, 60, 3, v(-15, -20, -3)))
        return shape, line(shape, 8 if kind == "convex" else 0, 0, 29)
    A, B, C, D = a + up, b + up, c + up, d + up
    r = v(24 if case == "point" else 16, 5, 4)
    shape = solid([[a, d, c, b], [A, B, C, D], [a, b, B, A], [c, d, D, C], [d, a, A, D],
                   [B, b, r], [b, c, r], [c, C, r], [C, B, r]])
    return shape, line(shape, 8, 0, 15)


ENDINGS = ["boss-convex", "boss-concave", "round-convex", "round-concave",
           "split-convex", "split-concave", "point", "dent"]


@pytest.mark.parametrize("case", ENDINGS)
def test_an_edge_ends_on_a_curved_split_or_double_wall_as_occt_does(case):
    """Cut square, these left a sliver, a lump or a notch (0.04-0.07 mm3 at
    1 mm), or failed: now trimmed at the wall's own surface."""
    from freecad.blend import surface, validate
    from freecad.blend.geometry import Law

    shape, edge = _ending(case)
    result = surface.surface_built(shape, [(edge, Law([(0, 1.0)]))])
    stock = shape.makeFillet(1.0, [edge])
    assert validate.validate(result, shape).ok
    assert result.Volume == pytest.approx(stock.Volume, abs=1e-3)
    # A wall in two faces comes out in one: the cap and both pieces unify.
    assert len(result.Faces) == len(stock.Faces) - case.startswith("split")


@pytest.mark.parametrize("case", ENDINGS)
@pytest.mark.parametrize("law, section", [
    ([(0, 0.5), (0.5, 1.3), (1, 0.8)], "circular"), ([(0, 1.0)], "g2"),
    ([(0, 0.5), (0.5, 1.3), (1, 0.8)], "g2")])
def test_laws_and_g2_end_on_those_walls_and_leave_the_part_alone(case, law, section):
    from freecad.blend import surface, validate
    from freecad.blend.geometry import Law

    shape, edge = _ending(case)
    before = [f.Area for f in shape.Faces] + [e.Tolerance for e in shape.Edges]
    result = surface.surface_built(shape, [(edge, Law(law, section))])
    assert validate.validate(result, shape).ok
    # Unifying a cap with its wall once reshaped the part's own wall face in
    # place, and the next blend of the part went wrong (measured).
    assert [f.Area for f in shape.Faces] + [e.Tolerance for e in shape.Edges] == before


@pytest.mark.parametrize("far", ["lean-out", "lean-in", "boss"])
def test_a_corner_patch_edge_ends_on_its_far_wall_as_occt_does(far):
    """The corner's top-front edge runs on to a leaning wall or a boss: its
    wedge goes past and is trimmed there; at the corner, it stops for the patch."""
    import Part

    import FreeCAD
    from freecad.blend import surface, validate
    from freecad.blend.geometry import Law

    v = FreeCAD.Vector
    lean = {"lean-out": -4.0, "lean-in": 5.0, "boss": 0.0}[far]
    shape = Part.Face(Part.makePolygon([v(0, 0, 0), v(30, 0, 0), v(30 - lean, 20, 0),
                                        v(0, 20, 0), v(0, 0, 0)])).extrude(v(0, 0, 8))
    if far == "boss":
        shape = Part.makeBox(30, 20, 8).fuse(Part.makeCylinder(4, 12, v(30, 3, 0)))
        shape = shape.removeSplitter()
    edges = [e for e in shape.Edges
             if any((x.Point - v(0, 0, 8)).Length < 1e-6 for x in e.Vertexes)]
    result = surface.surface_built(shape, [(e, Law([(0, 1.0)])) for e in edges])
    stock = shape.makeFillet(1.0, edges)
    assert validate.validate(result, shape).ok
    # The patch itself differs from OCCT's corner by 0.005 mm3 (square ends too).
    assert result.Volume == pytest.approx(stock.Volume, abs=1e-2)
    assert len(result.Faces) == len(stock.Faces)


@pytest.mark.parametrize("case, reason", [
    ("sphere", "curve across"), ("outline-corner", "meets itself at a corner")])
def test_curved_edges_out_of_scope_say_why(case, reason):
    import Part

    import FreeCAD
    from freecad.blend import surface

    if case == "sphere":
        shape = Part.makeBox(10, 10, 10).cut(Part.makeSphere(4, FreeCAD.Vector(0, 0, 10)))
        edges = [e for e in shape.Edges if not e.Degenerated
                 and e.Curve.TypeId == "Part::GeomCircle"]
    else:
        # A closed spline through the same first and last point, not
        # periodic: the outline has a corner where it meets itself.
        curve = Part.BSplineCurve()
        curve.interpolate([FreeCAD.Vector(*p) for p in
                           [(0, 0, 0), (10, 5, 0), (20, -5, 0), (30, 0, 0), (30, 10, 0),
                            (0, 10, 0), (0, 0, 0)]])
        shape = Part.Face(Part.Wire(curve.toShape())).extrude(FreeCAD.Vector(0, 0, 5))
        edges = [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomBSplineCurve"]
    assert reason in surface.applicable(shape, [(edges[0], 1.0)])


def test_bridges_keep_to_flat_faces():
    """The bridges' profiles take one face normal for the whole edge."""
    from freecad.blend import surface

    shape = _cylinder()
    specs = [(_rims(shape)[0], 1.0)]
    assert surface.applicable(shape, specs) is None
    assert "not straight" in surface.applicable(shape, specs, curved=False)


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

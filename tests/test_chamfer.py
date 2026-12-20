# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Chamfers through the solver, the panel and the document: equal, two
distances, and a distance and an angle, each landing on the face it was
asked for."""
import math

import pytest


def _part(doc, shape, name="Part"):
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = shape
    doc.recompute()
    return obj


def _corner_edge(shape):
    """The edge along z through the origin."""
    return next(e for e in shape.Edges
                if e.BoundBox.XMax < 1e-9 and e.BoundBox.YMax < 1e-9
                and e.BoundBox.ZLength > 1e-6)


def _on(shape, plane):
    """The face of ``shape`` lying on ``x=0`` or ``y=0``."""
    from freecad.blend import geometry

    edge = _corner_edge(shape)
    for face in geometry.adjacent_faces(shape, edge):
        u, v = face.Surface.parameter(face.CenterOfMass)
        normal = face.normalAt(u, v)
        if (plane == "x" and abs(abs(normal.x) - 1) < 1e-9) or \
           (plane == "y" and abs(abs(normal.y) - 1) < 1e-9):
            return face
    raise AssertionError("no face on %s=0" % plane)


def _cut_back(result):
    """How far the chamfer at the origin edge cuts back along x=0 (in y) and
    along y=0 (in x)."""
    along_x = min(v.Point.x for v in result.Vertexes
                  if abs(v.Point.y) < 1e-6 and abs(v.Point.z) < 1e-6 and v.Point.x > 1e-6)
    along_y = min(v.Point.y for v in result.Vertexes
                  if abs(v.Point.x) < 1e-6 and abs(v.Point.z) < 1e-6 and v.Point.y > 1e-6)
    return along_y, along_x


def _chamfer_on_x(shape, on_x, on_y):
    from freecad.blend import geometry

    edge = _corner_edge(shape)
    first = geometry.first_point(shape, edge, _on(shape, "x"))
    return edge, geometry.Chamfer(on_x, on_y, first)


def _reordered(box):
    """The same box with its faces in the opposite order: the edge's
    ancestor faces come the other way round."""
    import Part

    return Part.Solid(Part.Shell(list(reversed(box.Faces))))


def test_each_distance_lands_on_the_face_it_was_asked_for():
    import Part

    from freecad.blend import strategies

    for box in (Part.makeBox(10, 10, 10), _reordered(Part.makeBox(10, 10, 10))):
        edge, chamfer = _chamfer_on_x(box, 3.0, 1.0)
        result = strategies.build(box, [(edge, chamfer)])
        assert result.isValid()
        assert _cut_back(result) == pytest.approx((3.0, 1.0))
        assert 1000 - result.Volume == pytest.approx(0.5 * 3 * 1 * 10)


def test_stock_part_chamfer_swaps_them_when_the_faces_come_round_the_other_way(doc):
    """What ``first`` is for: the same numbers, a different result."""
    import Part

    box = Part.makeBox(10, 10, 10)
    swapped = _reordered(box)
    cuts = []
    for shape in (box, swapped):
        index = next(i for i, e in enumerate(shape.Edges, 1)
                     if e.isSame(_corner_edge(shape)))
        part = _part(doc, shape, "B%d" % len(cuts))
        chamfer = doc.addObject("Part::Chamfer", "C%d" % len(cuts))
        chamfer.Base = part
        chamfer.Edges = [(index, 3.0, 1.0)]
        doc.recompute()
        cuts.append(_cut_back(chamfer.Shape))
    assert cuts[0] == pytest.approx(tuple(reversed(cuts[1])))


def test_swapped_puts_the_first_distance_on_the_other_face():
    import Part

    from freecad.blend import geometry, strategies

    box = Part.makeBox(10, 10, 10)
    edge, chamfer = _chamfer_on_x(box, 3.0, 1.0)
    turned = geometry.swapped(chamfer, box, edge)
    assert _cut_back(strategies.build(box, [(edge, turned)])) == pytest.approx((1.0, 3.0))


@pytest.mark.parametrize(("sides", "angle", "expected"), [
    (4, 45.0, 1.0),                         # a box edge: equal
    (4, 30.0, math.tan(math.radians(30))),  # d sin 30 / sin 60
    (6, 30.0, 1.0),                         # a hexagon's 120 degrees: 30 is equal
    (6, 45.0, math.sin(math.radians(45)) / math.sin(math.radians(15))),
])
def test_a_distance_and_angle_is_a_second_distance(sides, angle, expected):
    import Part

    from freecad.blend import geometry

    prism = Part.Face(Part.makePolygon(
        [Part.Vertex(10 * math.cos(2 * math.pi * k / sides),
                     10 * math.sin(2 * math.pi * k / sides), 0).Point
         for k in range(sides + 1)])).extrude(Part.Vertex(0, 0, 5).Point)
    edge = next(e for e in prism.Edges if e.BoundBox.ZLength > 1)
    assert geometry.by_angle(prism, edge, 1.0, angle) == pytest.approx(expected)


def test_an_angle_that_never_meets_the_other_face_is_refused():
    import Part

    from freecad.blend import geometry

    box = Part.makeBox(10, 10, 10)
    with pytest.raises(ValueError, match="under 90.0"):
        geometry.by_angle(box, box.Edges[0], 1.0, 95.0)


def test_preflight_gives_each_face_its_own_distance():
    """A 4 mm side and a 10 mm side: 6 along the long one and 2 along the
    short one fits, as stock builds it; the other way round does not."""
    import Part

    from freecad.blend import feasibility, strategies, validate

    block = Part.makeBox(4, 10, 10)
    edge, fits = _chamfer_on_x(block, 6.0, 2.0)
    refusals, _ = feasibility.check(block, [(edge, fits)])
    assert not refusals
    built = strategies.build(block, [(edge, fits)])
    assert validate.validate(built, source=block, specs=[(edge, fits)])

    _, too_big = _chamfer_on_x(block, 2.0, 6.0)
    refusals, _ = feasibility.check(block, [(edge, too_big)])
    assert refusals and refusals[0]["reason"].startswith("distance 6.000 exceeds")


def test_a_chamfer_runs_on_round_a_smooth_run_as_a_chamfer():
    import Part

    from freecad.blend import geometry, strategies, surface

    slab = Part.makeBox(20, 20, 5)
    upright = [e for e in slab.Edges if abs(e.BoundBox.ZLength - 5) < 1e-6]
    slab = slab.makeFillet(3.0, upright)
    top = next(e for e in slab.Edges
               if abs(e.BoundBox.ZMin - 5) < 1e-6 and abs(e.BoundBox.ZMax - 5) < 1e-6)
    specs = surface.runs_on(slab, [(top, geometry.Chamfer(1.0))])
    assert len(specs) == 8 and all(geometry.is_chamfer(s) for s in specs)

    result, attempts = strategies.solve(slab, [(top, geometry.Chamfer(1.0))])
    assert result is not None, strategies.explain(attempts)
    assert result.Volume == pytest.approx(slab.makeChamfer(1.0, [top]).Volume, rel=1e-9)


def test_a_cones_apex_is_left_out_as_stock_leaves_it():
    """``makeChamfer`` refuses a degenerate edge; there is nothing to cut."""
    from corpus import cases
    from freecad.blend import geometry, strategies

    shape, specs, _note = cases.build("cone-point")
    assert any(e.Degenerated for e, *_ in specs)
    chamfers = [(spec[0], geometry.Chamfer(geometry.largest(spec))) for spec in specs]
    result, attempts = strategies.solve(shape, chamfers)
    assert result is not None, strategies.explain(attempts)


def test_mixed_distances_build_with_a_part_chamfer():
    import Part

    from freecad.blend import geometry, strategies

    box = Part.makeBox(10, 10, 10)
    specs = [(box.Edges[0], geometry.Chamfer(1.0)), (box.Edges[2], geometry.Chamfer(2.0))]
    result, attempts = strategies.solve(box, specs)
    assert result is not None, strategies.explain(attempts)
    assert 1000 - result.Volume == pytest.approx(0.5 * 10 + 0.5 * 4 * 10)


def test_chamfers_are_not_given_to_the_bridges():
    import Part

    from freecad.blend import bridge, geometry, strategies, surface

    box = Part.makeBox(10, 10, 10)
    specs = [(box.Edges[0], geometry.Chamfer(1.0))]
    assert strategies.applicable(strategies.all_at_once, specs)
    assert strategies.applicable(surface.surface_built, specs)  # after OCCT's
    assert not any(strategies.applicable(s, specs) for s in bridge.EXACT)


def test_a_chamfer_crosses_to_the_worker_and_back():
    import Part

    from freecad.blend import _worker, geometry

    box = Part.makeBox(10, 10, 10)
    edge, chamfer = _chamfer_on_x(box, 3.0, 1.0)
    specs = [(edge, chamfer), (box.Edges[5], geometry.Chamfer(2.0))]
    back = _worker.decode_specs(box, *_worker.encode_specs(box, specs))
    assert [s[1] for s in back] == [s[1] for s in specs]
    assert back[0][1].first == chamfer.first


def test_a_plain_chamfer_is_written_as_a_part_chamfer(doc):
    import Part

    from freecad.blend import feature, strategies

    box = _part(doc, _reordered(Part.makeBox(10, 10, 10)))
    edge, chamfer = _chamfer_on_x(box.Shape, 3.0, 1.0)
    _result, attempts = strategies.solve(box.Shape, [(edge, chamfer)])
    obj = feature.write(doc, box, [(edge, chamfer)], attempts, name="Chamfer")
    assert obj.TypeId == "Part::Chamfer"
    assert _cut_back(obj.Shape) == pytest.approx((3.0, 1.0))


def test_an_advanced_chamfer_by_angle_follows_its_faces(doc):
    import Part

    from freecad.blend import advanced, feature, geometry

    box = _part(doc, Part.makeBox(10, 10, 10))
    edge = _corner_edge(box.Shape)
    first = geometry.first_point(box.Shape, edge, _on(box.Shape, "x"))
    chamfer = geometry.Chamfer(2.0, geometry.by_angle(box.Shape, edge, 2.0, 60.0), first)
    obj = advanced.create(doc, box, [(edge, chamfer)], angles=[60.0])
    assert obj.Kind == "Chamfer" and obj.Shape.isValid()
    on_x, on_y = _cut_back(obj.Shape)
    assert (on_x, on_y) == pytest.approx((2.0, 2.0 * math.tan(math.radians(60))))

    obj.Angles = [30.0]
    doc.recompute()
    assert _cut_back(obj.Shape) == pytest.approx((2.0, 2.0 * math.tan(math.radians(30))))

    plain, why = feature.expand(obj)
    assert why is None and plain.TypeId == "Part::Chamfer"
    assert _cut_back(plain.Shape) == pytest.approx((2.0, 2.0 * math.tan(math.radians(30))))


def test_the_panel_sizes_swaps_and_checks_chamfers(doc):
    import Part

    from freecad.blend import isolation, panel

    box = _part(doc, Part.makeBox(10, 10, 10))
    name = next("Edge%d" % i for i, e in enumerate(box.Shape.Edges, 1)
                if e.isSame(_corner_edge(box.Shape)))
    model = panel.Model(box, [name], radius=3.0, kind=panel.CHAMFER)
    model.mode = panel.TWO
    model.rows[0].other = 1.0
    report = model.check(isolation.NEVER)
    assert report.ok, report.text()
    before = _cut_back(report.result)

    model.swap({name})
    after = _cut_back(model.check(isolation.NEVER).result)
    assert after == pytest.approx(tuple(reversed(before)))
    assert model.first_face_name(model.rows[0]).startswith("Face")

    model.mode = panel.ANGLE
    model.rows[0].angle = 100.0
    report = model.check(isolation.NEVER)
    assert not report.ok and "never meet the other face" in report.text()


def test_the_panel_refuses_a_chamfer_too_big_and_says_how_big(doc):
    import Part

    from freecad.blend import isolation, panel

    box = _part(doc, Part.makeBox(10, 10, 10))
    model = panel.Model(box, ["Edge%d" % i for i in range(1, 13)], radius=6.0,
                        kind=panel.CHAMFER)
    report = model.check(isolation.NEVER)
    assert not report.ok and not report.suggestions
    assert "can take up to 5.000 mm (asked 6.000)" in report.text()
    assert all(limit == pytest.approx(5.0) for limit in model.limits())


def test_editing_an_advanced_chamfer_gives_back_its_rows(doc):
    import Part

    from freecad.blend import advanced, panel

    box = _part(doc, Part.makeBox(10, 10, 10))
    model = panel.Model(box, ["Edge1", "Edge3"], radius=2.0, kind=panel.CHAMFER)
    model.mode = panel.ANGLE
    model.rows[1].angle = 30.0
    model.swap({"Edge1"})
    obj = advanced.create(doc, box, model.specs(), angles=model.angles())
    assert obj.Shape.isValid()

    again = panel.model_for(obj)
    assert again.chamfers and again.mode == panel.ANGLE
    assert [r.angle for r in again.rows] == [45.0, 30.0]
    assert [s[1] for s in again.specs()] == [s[1] for s in model.specs()]

    again.rows[0].radius = 1.0
    again.write_to(obj)
    doc.recompute()
    assert obj.Radii[0] == 1.0 and obj.Shape.isValid()


# --- built from cross-sections (surface.py) ----------------------------------

def _top_rim(cylinder):
    return next(e for e in cylinder.Edges
                if e.Curve.TypeId == "Part::GeomCircle" and e.BoundBox.ZMin > 9)


@pytest.mark.parametrize("which", ["equal", "two", "rim"])
def test_built_from_sections_a_constant_chamfer_is_stocks_exactly(which):
    import Part

    from freecad.blend import geometry, surface

    if which == "rim":
        shape = Part.makeCylinder(5, 10)
        edge, chamfer = _top_rim(shape), geometry.Chamfer(1.0)
        stock = shape.makeChamfer(1.0, [edge])
    else:
        shape = Part.makeBox(10, 10, 10)
        edge, chamfer = _chamfer_on_x(shape, 3.0, 1.0 if which == "two" else 3.0)
        stock = shape.makeChamfer(3.0, 1.0 if which == "two" else 3.0, [edge])
        if which == "two":
            assert _cut_back(stock) == pytest.approx((3.0, 1.0))
    built = surface.surface_built(shape, [(edge, chamfer)])
    assert built.isValid()
    assert built.Volume == pytest.approx(stock.Volume, rel=1e-9)
    # A closed edge is swept in two halves: its cone comes in two pieces.
    assert len(built.Faces) == len(stock.Faces) + (1 if which == "rim" else 0)


def test_a_tapered_chamfer_takes_what_its_sections_say():
    """1 mm to 3 mm along 10 mm, 3 x 1 on the faces: 1.5 d^2 along it."""
    import Part

    from freecad.blend import geometry, strategies

    box = Part.makeBox(10, 10, 10)
    edge, chamfer = _chamfer_on_x(box, 1.0, 1.0)
    taper = geometry.Chamfer(1.0, 3.0, chamfer.first,
                             geometry.Law([(0.0, 1.0), (1.0, 3.0)]))
    result, attempts = strategies.solve(box, [(edge, taper)])
    assert result is not None, strategies.explain(attempts)
    assert attempts[-1].name == "surface_built"
    removed = 1000 - result.Volume
    assert removed == pytest.approx(1.5 * 10 * (1 + 2 + 4 / 3), rel=1e-3)  # int 1.5 (1+2t)^2


def test_a_chamfer_law_on_a_rim_lies_between_its_sizes():
    import Part

    from freecad.blend import geometry, strategies

    cylinder = Part.makeCylinder(5, 10)
    rim = _top_rim(cylinder)
    law = geometry.Law([(0.0, 0.5), (0.5, 1.5), (1.0, 0.5)])
    result, attempts = strategies.solve(cylinder, [(rim, geometry.Chamfer(0.5, law=law))])
    assert result is not None, strategies.explain(attempts)
    small, large = (cylinder.makeChamfer(d, [rim]).Volume for d in (0.5, 1.5))
    assert large < result.Volume < small


def test_chamfers_meeting_at_corners_are_mitred():
    """Each wedge runs the whole edge, their union cut at once. Two chamfers
    and an edge left sharp: as stock's. Three at a corner: a mitre to a point,
    where stock cuts a small triangle off it (a twelfth of d^3 here)."""
    import Part

    from freecad.blend import geometry, surface

    box = Part.makeBox(10, 10, 10)
    top = [e for e in box.Edges if e.BoundBox.ZMin > 9.999 and e.BoundBox.ZLength < 1e-9]
    built = surface.surface_built(box, [(e, geometry.Chamfer(1.5)) for e in top])
    assert built.isValid()
    assert built.Volume == pytest.approx(box.makeChamfer(1.5, top).Volume, rel=1e-9)

    every = surface.surface_built(box, [(e, geometry.Chamfer(1.0)) for e in box.Edges])
    assert every.isValid() and len(every.Solids) == 1
    assert every.Volume - box.makeChamfer(1.0, box.Edges).Volume == pytest.approx(8 / 12)


def test_a_chamfer_running_off_its_face_is_not_built_as_asked():
    """A wall 1 mm thick at its top, a 2 mm chamfer on it: a flat would cut
    right across onto the far side. Valid, and not what was asked."""
    import Part

    from freecad.blend import geometry, strategies, surface

    wall = Part.makeBox(1, 10, 10)
    edge = next(e for e in wall.Edges if e.BoundBox.ZMin > 9.999
                and e.BoundBox.XMax < 1e-9 and e.BoundBox.YLength > 1)
    spec = (edge, geometry.Chamfer(2.0, law=geometry.Law([(0.0, 2.0), (1.0, 0.5)])))
    assert "runs off the face" in surface.chamfer_overflow(wall, spec, [spec])
    result, attempts = strategies.solve(wall, [spec], preflight=False)
    assert result is None and "runs off the face" in strategies.explain(attempts)


def test_a_varying_chamfer_is_left_to_the_surface_builder():
    import Part

    from freecad.blend import geometry, strategies, surface

    box = Part.makeBox(10, 10, 10)
    law = geometry.Law([(0.0, 1.0), (1.0, 2.0)])
    specs = [(box.Edges[0], geometry.Chamfer(1.0, law=law))]
    assert strategies.applicable(surface.surface_built, specs)
    assert not strategies.applicable(strategies.all_at_once, specs)
    assert geometry.largest(specs[0]) == 2.0 and geometry.smallest(specs[0]) == 1.0
    assert geometry.Chamfer(1.0, 2.0, law=geometry.Law([(0, 3.0), (1, 3.0)])) == \
        geometry.Chamfer(3.0, 6.0)  # a constant law: the other keeps its proportion


def test_a_varying_chamfer_crosses_to_the_worker_and_back():
    import Part

    from freecad.blend import _worker, geometry

    box = Part.makeBox(10, 10, 10)
    edge, chamfer = _chamfer_on_x(box, 1.0, 2.0)
    varying = geometry.Chamfer(1.0, 2.0, chamfer.first, geometry.Law([(0, 1.0), (1, 2.5)]))
    back = _worker.decode_specs(box, *_worker.encode_specs(box, [(edge, varying)]))
    assert back[0][1] == varying


def test_the_panel_tapers_a_chamfer_and_the_object_keeps_it(doc):
    import Part

    from freecad.blend import advanced, feature, isolation, panel

    box = _part(doc, Part.makeBox(10, 10, 10))
    model = panel.Model(box, ["Edge1"], radius=1.0, kind=panel.CHAMFER)
    model.mode = panel.ANGLE
    model.rows[0].angle = 30.0
    model.rows[0].end = 2.0
    report = model.check(isolation.NEVER)
    assert report.ok, report.text()
    assert report.attempts[-1].name == "surface_built"

    obj = feature.write(doc, box, model.specs(), report.attempts, name="Chamfer",
                        angles=model.angles())
    assert obj.TypeId == "Part::FeaturePython" and obj.Shape.isValid()
    assert list(obj.EndRadii) == [2.0] and list(obj.Laws) == [""]
    assert obj.Shape.Volume == pytest.approx(report.result.Volume, rel=1e-9)

    again = panel.model_for(obj)
    assert again.rows[0].end == 2.0 and again.rows[0].angle == 30.0
    plain, why = feature.expand(obj)
    assert plain is None and "varies along its edge" in why

    obj.Laws = ["0:1, 0.5:2, 1:1"]
    doc.recompute()
    assert obj.Shape.isValid() and advanced.is_chamfer(obj)

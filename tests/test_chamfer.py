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


def test_chamfers_take_the_bridges_that_change_the_part_only():
    """Suppress and restore, rejoin and trim change the part, not the blend's
    section; the cliff and rolling across ride a ball's arc."""
    import Part

    from freecad.blend import bridge, geometry, strategies, surface

    box = Part.makeBox(10, 10, 10)
    specs = [(box.Edges[0], geometry.Chamfer(1.0))]
    assert strategies.applicable(strategies.all_at_once, specs)
    assert strategies.applicable(surface.surface_built, specs)  # after OCCT's
    taken = [s.__name__ for s in (bridge.rejoined, *bridge.EXACT)
             if strategies.applicable(s, specs)]
    assert taken == ["rejoined", "bridge_r1", "bridge_r2"]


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
    assert not report.ok
    assert {s.key for s in report.suggestions} == {"flat-across", "fit"}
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


def test_inside_chamfers_meeting_at_corners_fill_the_mitre():
    """A pocket's floor edges, its upright ones left sharp: as stock's. A
    shell's inside, three at each of 4 corners: the inside mitre, where
    stock fills a twelfth of d^3 more in each."""
    from freecad.blend import surface

    shape, chamfers = _corpus_chamfers("pocket-floor")
    built = surface.surface_built(shape, chamfers)
    assert built.isValid()
    assert built.Volume == pytest.approx(
        shape.makeChamfer(2.0, [s[0] for s in chamfers]).Volume, abs=1e-6)

    shape, chamfers = _corpus_chamfers("shell-inner")
    built = surface.surface_built(shape, chamfers)
    assert built.isValid() and len(built.Solids) == 1
    stock = shape.makeChamfer(3.0, [s[0] for s in chamfers])
    assert stock.Volume - built.Volume == pytest.approx(4 * 27 / 12, abs=1e-6)


def test_a_tapered_chamfer_round_a_pockets_floor_is_built():
    """Stock cannot vary a chamfer; round the floor, each edge from 2 to 1."""
    from freecad.blend import geometry, surface, validate

    shape, chamfers = _corpus_chamfers("pocket-floor")
    taper = [(s[0], geometry.Chamfer(2.0, law=geometry.Law([(0, 2.0), (1, 1.0)])))
             for s in chamfers]
    built = surface.surface_built(shape, taper)
    assert built.isValid() and validate.validate(built, source=shape, specs=taper)
    constant = surface.surface_built(shape, chamfers)
    assert shape.Volume < built.Volume < constant.Volume


def _l_end(d=2.0):
    """An L, its inside edge and the end face's two edges along its faces."""
    import Part

    from freecad.blend import geometry

    shape = Part.makeBox(20, 20, 4).fuse(Part.makeBox(20, 4, 20)).removeSplitter()

    def find(test):
        return next(e for e in shape.Edges if test(e.BoundBox))

    edges = [
        find(lambda b: b.XLength > 19 and abs(b.YMin - 4) < 1e-9 and abs(b.ZMin - 4) < 1e-9),
        find(lambda b: b.XMax < 1e-9 and abs(b.ZMin - 4) < 1e-9 and b.ZLength < 1e-9
             and b.YMin > 3.9),
        find(lambda b: b.XMax < 1e-9 and abs(b.YMin - 4) < 1e-9 and b.YLength < 1e-9
             and b.ZMin > 3.9),
    ]
    return shape, [(e, geometry.Chamfer(d)) for e in edges]


def test_an_inside_chamfer_meeting_outside_ones_makes_stocks_corner():
    """The inside chamfer's square end, the end face's edges chamfered: one
    flat face from the end face's corner, as stock's, face for face."""
    from freecad.blend import surface

    shape, chamfers = _l_end()
    built = surface.surface_built(shape, chamfers)
    stock = shape.makeChamfer(2.0, [s[0] for s in chamfers])
    assert built.isValid() and len(built.Faces) == len(stock.Faces)
    assert built.cut(stock).Volume + stock.cut(built).Volume == pytest.approx(0, abs=1e-6)


@pytest.mark.parametrize("name, corners", [
    ("l-bracket-inner-corner", 10),  # 10 outside corners, 2 mixed
    ("l-bracket-large", 10),
    ("shell-all-edges-2mm", 8 - 4),  # 8 outside, 4 inside, 4 mixed at the rim
])
def test_parts_with_mixed_corners_differ_from_stock_only_at_the_others(name, corners):
    """Stock's at the mixed corners; elsewhere the mitre, a twelfth of d^3
    from stock's at each outside corner, and the other way at an inside one."""
    from freecad.blend import surface

    shape, chamfers = _corpus_chamfers(name)
    built = surface.surface_built(shape, chamfers)
    d = chamfers[0][1].distance
    stock = shape.makeChamfer(d, [s[0] for s in chamfers])
    assert built.isValid()
    assert built.Volume - stock.Volume == pytest.approx(corners * d ** 3 / 12, abs=1e-6)


def _l_end_two(inside, on_end, on_wall):
    """``_l_end``, the inside chamfer ``inside`` (on the base's top, on the
    wall's front), the outside ones ``on_end`` on the end face and ``on_wall``
    on the inside chamfer's faces."""
    from freecad.blend import geometry

    shape, chamfers = _l_end()
    edge = chamfers[0][0]
    top = next(f for f in geometry.adjacent_faces(shape, edge)
               if abs(f.Surface.Axis.z) > 0.9)
    out = [(edge, geometry.Chamfer(inside[0], inside[1],
                                   geometry.first_point(shape, edge, top)))]
    for edge, _chamfer in chamfers[1:]:
        end = next(f for f in geometry.adjacent_faces(shape, edge)
                   if abs(f.Surface.Axis.x) > 0.9)
        out.append((edge, geometry.Chamfer(on_end, on_wall,
                                           geometry.first_point(shape, edge, end))))
    return shape, out


@pytest.mark.parametrize("on_end, on_wall", [(1, 2), (3, 2), (1, 1), (2, 3), (3, 1),
                                             (0.5, 3), (3, 0.5)])
def test_outside_chamfers_with_two_distances_make_stocks_mixed_corner(on_end, on_wall):
    """Outside chamfers alike, ``e`` on the end face and ``w`` on the inside
    chamfer's: stock's one flat face, through the inside chamfer's
    cross-section ``w`` along it, face for face."""
    from freecad.blend import strategies, surface

    shape, chamfers = _l_end_two((2, 2), on_end, on_wall)
    built = surface.surface_built(shape, chamfers)
    stock = strategies.build(shape, chamfers)
    assert built.isValid() and len(built.Faces) == len(stock.Faces)
    assert built.cut(stock).Volume + stock.cut(built).Volume == pytest.approx(0, abs=1e-6)


def test_other_mixed_corners_are_refused_by_name():
    from freecad.blend import geometry, surface

    shape, chamfers = _l_end()
    uneven = chamfers[:2] + [(chamfers[2][0], geometry.Chamfer(1.5))]
    assert "the two outside ones unlike" in surface.applicable(shape, uneven)
    # Stock's corner face is twisted with the inside chamfer's two distances.
    shape, chamfers = _l_end_two((2, 1), 2, 2)
    assert "the inside one has two distances" in surface.applicable(shape, chamfers)
    shape, chamfers = _corpus_chamfers("rib-root-meets-plate-edge")
    assert "other than an inside chamfer's square end" in surface.applicable(shape, chamfers)


def _outline(*pieces):
    """A 10 mm slab over an outline: points joined by lines, a middle point
    in brackets for an arc through it."""
    import Part
    from FreeCAD import Vector

    edges = []
    for k, piece in enumerate(pieces):
        if isinstance(piece, list):
            continue
        after = pieces[(k + 1) % len(pieces)]
        end = pieces[(k + 2) % len(pieces)] if isinstance(after, list) else after
        a, b = Vector(*piece, 0), Vector(*end, 0)
        edges.append(Part.Arc(a, Vector(*after[0], 0), b).toShape()
                     if isinstance(after, list) else Part.makeLine(a, b))
    return Part.Face(Part.Wire(edges)).extrude(Vector(0, 0, 10))


def _outline_shape(name):
    """A shape and its edges round one outline: a slab's top, or the foot of
    a boss (the slab, standing on a plate)."""
    import Part
    from FreeCAD import Vector

    slab = {
        "l": lambda: _outline((0, 0), (20, 0), (20, 8), (8, 8), (8, 20), (0, 20)),
        "hexagon": lambda: _outline(*[(10 * math.cos(k * math.pi / 3),
                                       10 * math.sin(k * math.pi / 3)) for k in range(6)]),
        "triangle": lambda: _outline((0, 0), (20, 0), (5, 15)),
        "vee": lambda: _outline((0, 0), (20, 0), (20, 20), (10, 8), (0, 20)),
        "d": lambda: _outline((0, -8), [(8, 0)], (0, 8)),
        "bulge": lambda: _outline((0, 0), [(10, -3)], (20, 0), (20, 20), (0, 20)),
        "bite": lambda: _outline((0, 0), [(10, 4)], (20, 0), (20, 20), (0, 20)),
        "keyhole": lambda: Part.makeCylinder(8, 10).fuse(
            Part.makeBox(20, 6, 10, Vector(0, -3, 0))).removeSplitter(),
        "two-cylinders": lambda: Part.makeCylinder(8, 10).fuse(
            Part.makeCylinder(8, 10, Vector(10, 0, 0))).removeSplitter(),
    }[name.split("-foot")[0]]()
    if not name.endswith("-foot"):
        return slab, [e for e in slab.Edges if e.BoundBox.ZMin > 10 - 1e-6]
    shape = Part.makeBox(80, 80, 4, Vector(-40, -40, -4)).fuse(slab).removeSplitter()
    return shape, [e for e in shape.Edges
                   if abs(e.BoundBox.ZMin) < 1e-6 and abs(e.BoundBox.ZMax) < 1e-6
                   and e.BoundBox.XLength < 79 and e.BoundBox.YLength < 79]


def _sizes(shape, edges, kind):
    from freecad.blend import geometry

    if kind == "equal":
        return [(e, geometry.Chamfer(1.0)) for e in edges]
    if kind == "arcs larger":
        return [(e, geometry.Chamfer(0.5 if e.Curve.TypeId == "Part::GeomLine" else 2.5))
                for e in edges]
    out = []  # 1 on the flat the outline lies on, 2 on the walls
    for edge in edges:
        flat = next(f for f in geometry.adjacent_faces(shape, edge)
                    if f.Surface.TypeId == "Part::GeomPlane" and abs(f.Surface.Axis.z) > 0.9)
        out.append((edge, geometry.Chamfer(1.0, 2.0, geometry.first_point(shape, edge, flat))))
    return out


@pytest.mark.parametrize("kind", ["equal", "two distances"])
@pytest.mark.parametrize("name", [
    "l", "hexagon", "triangle", "vee", "d", "bulge", "bite", "keyhole", "two-cylinders",
    "l-foot", "hexagon-foot", "keyhole-foot"])
def test_chamfers_round_an_outline_meet_as_stocks_do(name, kind):
    """Corners at any angle, arcs into them, and corners turning inward (an
    L's top, a boss's foot), where each wedge ending at its edge's end left a
    post standing: d^3/3 at a square corner, on a part that is valid."""
    from freecad.blend import strategies, surface

    shape, edges = _outline_shape(name)
    chamfers = _sizes(shape, edges, kind)
    built = surface.surface_built(shape, chamfers)
    stock = strategies.build(shape, chamfers)
    assert built.isValid() and len(built.Solids) == 1
    assert built.cut(stock).Volume + stock.cut(built).Volume == pytest.approx(0, abs=1e-5)


def test_an_arc_with_the_larger_chamfer_reaches_a_wall_leaning_away():
    """Its wedge, square at the arc's end, left 2.9 mm3 standing there."""
    from freecad.blend import strategies, surface

    shape, edges = _outline_shape("bulge")
    chamfers = _sizes(shape, edges, "arcs larger")
    built = surface.surface_built(shape, chamfers)
    stock = strategies.build(shape, chamfers)
    assert built.isValid()
    assert built.cut(stock).Volume + stock.cut(built).Volume == pytest.approx(0, abs=1e-5)


@pytest.mark.parametrize("name", ["l", "hexagon", "vee", "d", "bulge", "keyhole", "l-foot"])
def test_varying_chamfers_round_an_outline_are_built(name):
    """Stock cannot vary a chamfer: 1 mm at every corner, 1.5 mid-edge, so
    between stock's at 1 and at 1.5."""
    from freecad.blend import geometry, strategies

    shape, edges = _outline_shape(name)
    law = geometry.Law([(0, 1.0), (0.5, 1.5), (1, 1.0)])
    result, attempts = strategies.solve(
        shape, [(e, geometry.Chamfer(1.0, law=law)) for e in edges])
    assert result is not None, strategies.explain(attempts)
    small, large = (abs(shape.makeChamfer(d, edges).Volume - shape.Volume) for d in (1.0, 1.5))
    assert small < abs(result.Volume - shape.Volume) < large


def test_a_curved_edge_with_no_wall_at_a_corner_is_refused_by_name():
    """An arc leaving its corner nearly along the next wall."""
    from freecad.blend import surface

    shape = _outline((0, 0), [(10, -9)], (20, 0), (20, 20), (0, 20))
    edges = [e for e in shape.Edges if e.BoundBox.ZMin > 10 - 1e-6]
    assert "no wall to end on" in surface.applicable(shape, _sizes(shape, edges, "equal"))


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


# --- smooth runs, seams and the corners' centres -----------------------------

def _solved(name):
    from freecad.blend import strategies

    shape, chamfers = _corpus_chamfers(name)
    result, attempts = strategies.solve(shape, chamfers)
    assert result is not None, strategies.explain(attempts)
    return shape, result, attempts[-1].name


def test_a_chamfer_round_a_rounded_top_is_exact():
    """3 round the top of a slab whose corners are 3 in radius, which stock
    cannot build: a triangle of 4.5 along the 56 of straights, and turned
    round the corners with its centroid 2 from their centres."""
    shape, result, _ = _solved("rounded-slab-top")
    assert result.isValid()
    assert shape.Volume - result.Volume == pytest.approx(
        4.5 * 56 + 2 * math.pi * 2 * 4.5, abs=1e-3)


def test_a_chamfer_past_the_corners_radius_is_refused_and_fitted():
    from freecad.blend import surface

    shape, chamfers = _corpus_chamfers("rounded-slab-top-oversized")
    arc = next(s for s in chamfers if s[0].Curve.TypeId == "Part::GeomCircle")
    assert "past the corner's centre" in surface.chamfer_overflow(shape, arc, chamfers)


def test_a_seam_between_faces_that_meet_flat_has_no_corner():
    from freecad.blend import geometry

    shape, chamfers = _corpus_chamfers("l-bracket-unsplit")
    seams = [s for s in chamfers if not geometry.has_corner(shape, s[0])]
    assert len(seams) == 6


def test_split_faces_are_merged_and_chamfered_as_stock_does_merged():
    shape, result, name = _solved("l-bracket-unsplit")
    assert name == "pre_healed"
    healed = shape.copy()
    healed.fix(1e-7, 1e-7, 1e-7)
    healed = healed.removeSplitter()
    stock = healed.makeChamfer(2.0, healed.Edges)
    assert result.Volume == pytest.approx(stock.Volume, abs=1e-6)


def test_a_chamfer_reaching_an_arcs_centre_is_turned_round_it():
    """3 over a fillet of 3: on its end faces the chamfer comes right to
    the fillet's axis, where a sweep does not build."""
    shape, result, name = _solved("filleted-box-all-edges")
    assert name == "surface_built" and result.isValid()
    # Measured: 2.5, 2.9 and 2.99, which the sweep builds, take 257.21,
    # 329.20 and 345.91, running smoothly up to it.
    assert shape.Volume - result.Volume == pytest.approx(347.7743, abs=1e-3)

    # Away from the origin the sweep raises there instead of coming out bad.
    import FreeCAD

    from freecad.blend import strategies

    again, chamfers = _corpus_chamfers("filleted-box-all-edges")
    index = [next(i for i, e in enumerate(again.Edges) if e.isSame(s[0])) for s in chamfers]
    moved = again.copy()
    moved.translate(FreeCAD.Vector(250, 300, 0))
    far, attempts = strategies.solve(moved, [(moved.Edges[i], s[1])
                                             for i, s in zip(index, chamfers, strict=True)])
    assert far is not None, strategies.explain(attempts)
    assert far.Volume == pytest.approx(result.Volume, abs=1e-6)


# --- when a chamfer does not fit: bridges and suggestions ---------------------

def _corpus_chamfers(name):
    from corpus import cases
    from freecad.blend import geometry

    shape, specs, _note = cases.build(name)
    return shape, [(s[0], geometry.Chamfer(geometry.largest(s))) for s in specs]


def test_the_diagnosis_gives_each_face_its_own_distance():
    """4 mm of face one side, 10 the other: 6 along the long face and 2 along
    the short one fits; its fit is the larger distance that would."""
    import Part

    from freecad.blend import diagnosis

    block = Part.makeBox(4, 10, 10)
    edge, fits = _chamfer_on_x(block, 6.0, 2.0)
    found = diagnosis.diagnose_edge(block, (edge, fits), [(edge, fits)])
    assert found.fits_as_asked and found.fit == pytest.approx(10.0)
    _, too_big = _chamfer_on_x(block, 2.0, 6.0)
    found = diagnosis.diagnose_edge(block, (edge, too_big), [(edge, too_big)])
    assert not found.fits_as_asked and found.fit == pytest.approx(4.0)
    assert found.kind == diagnosis.CLIFF


def test_a_concave_chamfer_by_a_hole_is_built_with_the_hole_suppressed():
    from freecad.blend import strategies

    shape, chamfers = _corpus_chamfers("hole-by-a-wall-foot")
    result, attempts = strategies.solve(shape, chamfers)
    assert result is not None, strategies.explain(attempts)
    assert attempts[-1].name == "bridge_r1"
    holes = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCylinder"]
    assert holes  # the hole stands, not capped


def test_two_chamfers_over_a_rib_are_offered_a_ridge():
    """A 1 mm rib, 0.6 asked on both top edges: each takes half the top."""
    from freecad.blend import bridge, diagnosis

    shape, chamfers = _corpus_chamfers("rib-top")
    found = diagnosis.diagnose(shape, chamfers, failed=True)
    offers = bridge.suggest_flat_across(shape, chamfers, found)
    assert [o.text for o in offers] == ["Meet the chamfers in a ridge across the narrow face"]
    ridge = offers[0]
    assert ridge.shape.isValid() and ridge.key == "flat-across"
    for i in ridge.edges:
        assert sorted((ridge.specs[i][1].distance, ridge.specs[i][1].other)) == \
            pytest.approx([0.5, 0.6])
    assert bridge.accepted(shape, chamfers, "flat-across") is not None


def test_a_chamfer_past_a_narrow_face_is_offered_the_flat_right_across():
    """A 4 mm chamfer on the lower edge of a 1 mm (1.414 across) chamfer: kept
    4 down the wall, across the old chamfer to its top edge."""
    from freecad.blend import bridge, diagnosis

    shape, chamfers = _corpus_chamfers("chamfer-lower-edge-oversized")
    found = diagnosis.diagnose(shape, chamfers, failed=True)
    offer, = bridge.suggest_flat_across(shape, chamfers, found)
    assert offer.text.startswith("Take the chamfer right across")
    assert shape.Volume - offer.shape.Volume == pytest.approx(
        0.5 * 4 * math.sqrt(2) * math.sin(math.radians(135)) * 30, rel=1e-6)


def test_fitting_a_chamfer_keeps_its_proportion():
    import Part

    from freecad.blend import bridge, diagnosis

    block = Part.makeBox(4, 10, 10)
    edge, chamfer = _chamfer_on_x(block, 2.0, 6.0)  # 6 where there is 4
    specs = [(edge, chamfer)]
    offers = bridge.suggest_fit(block, specs, diagnosis.diagnose(block, specs, failed=True))
    fitted = offers[0].specs[0][1]
    assert fitted.ratio == pytest.approx(3.0)
    assert fitted.other == pytest.approx(4.0 * bridge.FIT_MARGIN)
    assert offers[0].text.startswith("Fit the distance")


def test_suggestions_on_a_changed_part_come_back_from_the_worker():
    """A sliver closed up: its suggestion's edges are on the part it changed.
    The worker once dropped every offer over it (fillets too)."""
    from corpus import cases
    from freecad.blend import isolation

    shape, specs, _note = cases.build("step-sliver")
    offers = isolation.suggest(shape, specs)
    assert any(o.key == "sliver" for o in offers)


def test_the_panel_offers_chamfer_suggestions_and_keeps_the_one_taken(doc):
    from freecad.blend import advanced, feature, isolation, panel

    shape, chamfers = _corpus_chamfers("rib-top")
    part = _part(doc, shape)
    names = ["Edge%d" % next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(s[0]))
             for s in chamfers]
    model = panel.Model(part, names, radius=0.6, kind=panel.CHAMFER)
    report = model.check(isolation.NEVER)
    assert not report.ok and report.why
    keys = [s.key for s in report.suggestions]
    assert "flat-across" in keys and "fit" in keys

    model.apply(next(s for s in report.suggestions if s.key == "flat-across"))
    report = model.check(isolation.NEVER)
    assert report.ok and report.accepted is not None
    obj = feature.write(doc, part, model.specs(), report.attempts, name="Chamfer",
                        accept=model.accepted)
    assert obj.Accept == "flat-across" and advanced.is_chamfer(obj)
    assert obj.Shape.isValid() and "ridge" in obj.BridgeNote

    model.as_asked()
    model.apply(next(s for s in model.check(isolation.NEVER).suggestions if s.key == "fit"))
    assert all(row.radius < 0.6 for row in model.rows[:2])
    assert model.check(isolation.NEVER).ok


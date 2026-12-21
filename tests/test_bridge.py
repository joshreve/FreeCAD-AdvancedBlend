# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Bridges: intermediate geometry that makes a blend that does not fit, fit."""
import pytest


def _case(name):
    from corpus import cases

    return cases.build(name)[:2]


def _solve(name):
    from freecad.blend import strategies

    shape, specs = _case(name)
    result, attempts = strategies.solve(shape, specs)
    return shape, specs, result, attempts


def test_r1_suppresses_the_hole_blends_and_restores_it():
    import FreeCAD

    shape, specs, result, attempts = _solve("hole-near-corner")
    assert result is not None and attempts[-1].name == "bridge_r1"
    # The hole is still there, right through.
    for z in (0.5, 5, 9.5):
        assert not result.isInside(FreeCAD.Vector(3.5, 3.5, z), 1e-7, True)
    # And the corner is blended: the sharp corner point is gone.
    assert not result.isInside(FreeCAD.Vector(0.05, 10, 9.95), 1e-7, True)


def test_r3_rides_over_the_wall_top_at_the_radius_asked():
    import FreeCAD

    shape, specs, result, attempts = _solve("wall-foot-oversized")
    assert result is not None and attempts[-1].name == "bridge_r3"
    arcs = [e for e in result.slice(FreeCAD.Vector(0, 1, 0), 15.0)[0].Edges
            if e.Curve.TypeId == "Part::GeomCircle"]
    assert len(arcs) == 2
    for arc in arcs:
        assert arc.Curve.Radius == pytest.approx(4.0)
        tops = [v.Point for v in arc.Vertexes if abs(v.Point.z - 6) < 1e-6]
        assert tops, "the blend ends on the wall's top edge"


def test_a_blend_too_big_for_the_faces_themselves_is_not_bridged(doc):
    from test_advanced import _cut_box, _front_top

    from freecad.blend import strategies

    cut, _ = _cut_box(doc)
    result, attempts = strategies.solve(cut.Shape, [(_front_top(cut.Shape)[0], 30.0)])
    assert result is None
    assert all(not a.ok for a in attempts)


def test_the_zone_check_catches_a_change_far_from_the_edges():
    import FreeCAD
    import Part

    from freecad.blend import bridge

    shape, specs = _case("hole-near-corner")
    far = shape.cut(Part.makeBox(2, 2, 2, FreeCAD.Vector(18, 18, 0)))
    distance, limit = bridge.changed_outside(far, shape, specs)
    assert distance > limit
    with pytest.raises(bridge.Unchanged):
        bridge._guard(far, shape, specs)


@pytest.mark.parametrize("name, recipe", [
    ("rib-top", "R4"),
    ("slot-floor-overlap", "R4"),
    ("plate-front-overlap", "R4"),
    ("box-all-edges-oversized", "R5"),
    ("step-0.2", "R1"),
    ("plate-hole-near-edge", "R1"),
])
def test_what_cannot_be_built_exactly_is_offered(name, recipe):
    from corpus import oracle
    from freecad.blend import bridge

    shape, specs = _case(name)
    offered = bridge.suggest(shape, specs)
    assert recipe in [s.recipe for s in offered], offered
    for suggestion in offered:
        assert oracle.faults(suggestion.shape) == [], suggestion


def test_a_full_round_has_half_the_width():
    from freecad.blend import bridge

    shape, specs = _case("rib-top-2mm")
    rounds = [s for s in bridge.suggest(shape, specs) if s.recipe == "R4"]
    cylinders = [f for f in rounds[0].shape.Faces if f.Surface.TypeId == "Part::GeomCylinder"]
    assert cylinders and all(f.Surface.Radius == pytest.approx(1.0) for f in cylinders)


def test_the_fit_radius_becomes_a_law_where_the_room_varies():
    from freecad.blend import bridge, diagnosis, geometry

    shape, specs = _case("hole-near-corner")
    found = diagnosis.diagnose(shape, specs)
    fitted = bridge._fitted(specs[0], found[0])
    assert geometry.is_law(fitted)
    assert geometry.largest(fitted) == pytest.approx(3.0)
    assert geometry.smallest(fitted) <= found[0].fit


def test_suggestions_are_never_built_by_the_solver():
    shape, specs, result, attempts = _solve("rib-top")
    assert result is None


def test_the_isolated_solver_reaches_the_bridges_too():
    from freecad.blend import isolation

    shape, specs = _case("wall-foot-oversized")
    result, attempts = isolation.solve(shape, specs)
    assert result is not None and attempts[-1].name == "bridge_r3"


def _rib(doc):
    from corpus import cases

    part = doc.addObject("Part::Feature", "Rib")
    part.Shape = cases.build("rib-top-2mm")[0]
    doc.recompute()
    names = ["Edge%d" % (i + 1) for i, e in enumerate(part.Shape.Edges)
             if any(e.isSame(t) for t in cases.TOP_EDGES(part.Shape))]
    return part, names


def test_the_panel_offers_and_applies_a_full_round(doc):
    from freecad.blend import isolation, panel

    part, names = _rib(doc)
    model = panel.Model(part, names, radius=1.2)
    report = model.check(isolation.NEVER)
    assert not report.ok
    keys = [s.key for s in report.suggestions]
    assert "full-round" in keys and "fit" in keys
    assert "Instead, you could" in report.text()

    model.apply(report.suggestions[keys.index("full-round")])
    again = model.check(isolation.NEVER)
    assert again.ok and again.accepted.key == "full-round"
    assert "accepted (R4)" in again.text()


def test_applying_a_fit_rewrites_the_radii(doc):
    from freecad.blend import isolation, panel

    part, names = _rib(doc)
    model = panel.Model(part, names, radius=1.2)
    fit = next(s for s in model.check(isolation.NEVER).suggestions if s.key == "fit")
    model.apply(fit)
    assert not model.accepted
    assert min(row.largest for row in model.rows) < 1.2
    assert model.check(isolation.NEVER).ok


def test_an_accepted_bridge_is_parametric_and_survives_reopening(doc, tmp_path):
    import FreeCAD

    from freecad.blend import feature, isolation, panel

    part, names = _rib(doc)
    model = panel.Model(part, names, radius=1.2)
    report = model.check(isolation.NEVER)
    model.apply(next(s for s in report.suggestions if s.key == "full-round"))
    report = model.check(isolation.NEVER)
    blend = feature.write(doc, part, model.specs(), report.attempts, accept=model.accepted)
    assert blend.Accept == "full-round" and "Invalid" not in blend.State
    assert blend.BridgeNote.startswith("R4 (accepted)")
    assert not blend.BridgeShape.isNull()
    volume = blend.Shape.Volume

    path = str(tmp_path / "rib.FCStd")
    doc.saveCopy(path)
    reopened = FreeCAD.openDocument(path)
    name = reopened.Name
    try:
        again = reopened.getObject(blend.Name)
        again.touch()
        reopened.recompute()
        assert "Invalid" not in again.State, again.Diagnostics
        assert again.Accept == "full-round"
        assert again.Shape.Volume == pytest.approx(volume)
    finally:
        FreeCAD.closeDocument(name)


def test_a_bridged_blend_records_how(doc):
    from corpus import cases
    from freecad.blend import advanced

    part = doc.addObject("Part::Feature", "Wall")
    part.Shape = cases.build("wall-foot-oversized")[0]
    doc.recompute()
    specs = cases.specs_for(cases.CASES[cases.names().index("wall-foot-oversized")],
                            part.Shape)
    blend = advanced.create(doc, part, specs)
    assert "Invalid" not in blend.State, blend.Diagnostics
    assert blend.Strategy == "bridge_r3"
    assert blend.BridgeNote.startswith("R3:")
    assert blend.BridgeShape.Volume > 0


def test_expand_turns_a_plain_blend_into_a_stock_fillet(doc):
    from test_advanced import _cut_box, _front_top

    from freecad.blend import advanced, feature

    cut, _ = _cut_box(doc)
    blend = advanced.create(doc, cut, [(_front_top(cut.Shape)[0], 2.0)])
    assert blend.Strategy == "all_at_once"
    volume = blend.Shape.Volume
    fillet, why = feature.expand(blend)
    assert why is None and fillet.TypeId == "Part::Fillet"
    assert fillet.Shape.Volume == pytest.approx(volume)


def test_expand_says_why_a_bridge_stays(doc):
    from corpus import cases
    from freecad.blend import advanced, feature

    part = doc.addObject("Part::Feature", "Wall")
    part.Shape = cases.build("wall-foot-oversized")[0]
    doc.recompute()
    specs = cases.specs_for(cases.CASES[cases.names().index("wall-foot-oversized")],
                            part.Shape)
    blend = advanced.create(doc, part, specs)
    fillet, why = feature.expand(blend)
    assert fillet is None and "cliff" in why
    assert doc.getObject(blend.Name) is not None


def test_ok_after_check_does_not_solve_again(doc, monkeypatch):
    from freecad.blend import isolation, panel

    part, names = _rib(doc)
    model = panel.Model(part, names, radius=0.5)
    first = model.check(isolation.NEVER)
    calls = []
    monkeypatch.setattr(isolation, "choose", lambda *a, **k: calls.append(1) or (None, []))
    assert model.check(isolation.NEVER) is first and calls == []
    model.rows[0].radius = 0.4
    model.check(isolation.NEVER)
    assert calls == [1]


def test_a_failed_check_does_not_wait_for_the_suggestions(doc):
    import time

    from freecad.blend import isolation, panel

    part, names = _rib(doc)
    isolation.solve(part.Shape, [(part.Shape.Edges[0], 0.1)])  # warm the worker
    model = panel.Model(part, names, radius=1.2)
    report = model.check(isolation.ALWAYS)
    assert not report.ok
    if report.pending:
        assert "Looking for" in report.text()
    deadline = time.monotonic() + 60
    while report.pending and time.monotonic() < deadline:
        time.sleep(0.05)
    assert "full-round" in [s.key for s in report.suggestions]
    assert "Instead, you could" in report.text()


def test_removing_a_sliver_carries_the_blends_that_moved_with_it():
    from corpus import oracle
    from freecad.blend import bridge

    shape, specs = _case("step-sliver-all-edges")
    offer = next(s for s in bridge.suggest(shape, specs) if s.key == "sliver")
    assert "moved with the face" in offer.text
    assert "4 blends on it left out" in offer.text  # the step's own edges
    assert oracle.faults(offer.shape) == []


def test_a_full_round_on_a_tapered_rib_is_tangent_to_its_slanted_walls():
    from corpus import oracle
    from freecad.blend import bridge

    shape, specs = _case("tapered-rib-top")
    offer = next(s for s in bridge.suggest(shape, specs) if s.recipe == "R4")
    assert oracle.faults(offer.shape) == []
    rounds = [f for f in offer.shape.Faces if f.Surface.TypeId == "Part::GeomCylinder"]
    radius = rounds[0].Surface.Radius
    assert radius > 0.5  # more than half the top: the walls splay below it
    assert "radius %.3g" % radius in offer.text
    for wall in [f for f in offer.shape.Faces if f.Surface.TypeId == "Part::GeomPlane"
                 and abs(f.normalAt(0, 0).z) < 0.999 and abs(f.normalAt(0, 0).x) > 0.9]:
        for edge in wall.Edges:
            if any(edge.isSame(e) for e in rounds[0].Edges):  # where they meet
                middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
                n1 = wall.normalAt(*wall.Surface.parameter(middle))
                n2 = rounds[0].normalAt(*rounds[0].Surface.parameter(middle))
                assert n1.getAngle(n2) < 1e-6


def test_expand_puts_the_fillet_before_a_hole_modelled_as_its_own_cut(doc):
    import FreeCAD

    from corpus import cases
    from freecad.blend import advanced, feature

    box = doc.addObject("Part::Box", "Box")
    box.Length, box.Width, box.Height = 20, 20, 10
    hole = doc.addObject("Part::Cylinder", "Hole")
    hole.Radius, hole.Height = 2, 10
    hole.Placement.Base = FreeCAD.Vector(3.5, 3.5, 0)
    cut = doc.addObject("Part::Cut", "Cut")
    cut.Base, cut.Tool = box, hole
    doc.recompute()
    specs = [(e, 3.0) for e in cases.TWO_TOP_EDGES_AT_ORIGIN(cut.Shape)]
    blend = advanced.create(doc, cut, specs)
    assert blend.Strategy == "bridge_r1"
    volume = blend.Shape.Volume

    result, why = feature.expand(blend)
    assert why is None and result is cut
    assert cut.Base.TypeId == "Part::Fillet" and cut.Base.Base is box
    assert cut.Shape.Volume == pytest.approx(volume)
    assert doc.getObject("Blend") is None

    box.Height = 12  # still parametric, all stock
    doc.recompute()
    assert cut.Shape.isValid() and cut.Shape.BoundBox.ZMax == pytest.approx(12)


@pytest.mark.parametrize("lean", [0.0, 2.0, -2.0])
def test_r3_ends_on_a_wall_whose_ends_lean(lean):
    """The cliff blend at the foot of a wall with leaning ends: cut square, it
    left a lump at one end and a notch at the other (their volumes cancel)."""
    import FreeCAD
    import Part

    from freecad.blend import strategies

    v = FreeCAD.Vector
    wall = Part.Face(Part.makePolygon([v(14, 3, 3), v(16, 3 + lean, 3), v(16, 27, 3),
                                       v(14, 27 - lean, 3), v(14, 3, 3)])).extrude(v(0, 0, 3))
    shape = Part.makeBox(30, 50, 3, v(0, -10, 0)).fuse(wall).removeSplitter()
    feet = [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomLine" and e.Length > 15
            and abs(e.BoundBox.ZMin - 3) < 1e-6 and abs(e.BoundBox.ZMax - 3) < 1e-6
            and abs(e.BoundBox.XMin - e.BoundBox.XMax) < 1e-6]
    result, attempts = strategies.solve(shape, [(e, 4.0) for e in feet])
    assert result is not None and attempts[-1].name == "bridge_r3"
    assert len(result.Faces) == 11  # as with square ends: no slivers
    # Beside the wall, either side, 0.3 mm from the end wall's plane: nothing
    # past it, the blend behind it.
    for x in (16.3, 13.7):
        end = 3 + lean * (x - 14) / 2
        assert not result.isInside(v(x, end - 0.3, 3.2), 1e-7, True)
        assert result.isInside(v(x, end + 0.3, 3.2), 1e-7, True)


def _through(kind):
    """A part with a hole through an edge, the edge's pieces, and the hole."""
    import FreeCAD
    import Part

    v = FreeCAD.Vector
    if kind == "foot":
        part = Part.makeBox(30, 30, 3).fuse(Part.makeBox(30, 5, 15, v(0, 10, 3))).removeSplitter()
        holes, y, z = [Part.makeCylinder(1, 20, v(15, 10, -1))], 10, 3
    else:
        part, y, z = Part.makeBox(20, 20, 20), 0, 20
        holes = {"through": [Part.makeCylinder(1, 20, v(10, 0, 0))],
                 "blind": [Part.makeCylinder(1, 6, v(10, 0, 14))],
                 "slot": [Part.makeBox(2, 3, 5, v(9, -1, 15))],
                 "two": [Part.makeCylinder(1, 20, v(6, 0, 0)),
                         Part.makeCylinder(0.8, 20, v(14, 0, 0))]}[kind]

    def along(shape):
        return [e for e in shape.Edges if abs(e.BoundBox.YMin - y) < 1e-6
                and abs(e.BoundBox.YMax - y) < 1e-6 and abs(e.BoundBox.ZMin - z) < 1e-6
                and abs(e.BoundBox.ZMax - z) < 1e-6]

    shape = part
    for hole in holes:
        shape = shape.cut(hole)
    return part, holes, shape, along


@pytest.mark.parametrize("kind", ["through", "blind", "slot", "two", "foot"])
def test_an_edge_a_hole_splits_is_blended_whole_and_the_hole_cut_again(kind):
    """As if the round came before the hole: OCCT's round of the whole edge,
    then the hole. Each piece on its own would end square at a hole
    narrower than the blend; at a wall's foot the hole goes on through the
    fillet."""
    from freecad.blend import strategies

    part, holes, shape, along = _through(kind)
    pieces = along(shape)
    assert len(pieces) == len(holes) + 1
    areas = [f.Area for f in shape.Faces]
    result, attempts = strategies.solve(shape, [(p, 1.5) for p in pieces])
    assert result is not None and attempts[-1].name == "rejoined"
    stock = part.makeFillet(1.5, along(part))
    for hole in holes:
        stock = stock.cut(hole)
    assert result.isValid()
    assert result.Volume == pytest.approx(stock.Volume, abs=1e-3)
    assert len(result.Faces) == len(stock.Faces)
    assert [f.Area for f in shape.Faces] == areas


def test_a_law_runs_over_the_whole_edge_a_hole_splits():
    from freecad.blend import strategies
    from freecad.blend.geometry import Law

    _part, _holes, shape, along = _through("through")
    law = Law([(0, 1.2), (0.5, 1.8), (1, 1.2)])
    result, attempts = strategies.solve(shape, [(p, law) for p in along(shape)])
    assert result is not None and attempts[-1].name == "rejoined"
    assert result.isValid() and len(result.Faces) == 9
    # At a quarter of the whole edge the law gives 1.5; each piece on its own
    # would have had nearly its widest, 1.8, there. On the corner's bisector
    # a round's surface is r * (1 - 1/sqrt 2) in: 0.439 for 1.5, 0.527 for 1.8.
    import FreeCAD
    assert result.isInside(FreeCAD.Vector(5, 0.48, 19.52), 1e-7, True)
    assert not result.isInside(FreeCAD.Vector(5, 0.40, 19.60), 1e-7, True)


def test_only_one_piece_or_a_boss_is_left_to_the_ordinary_ways():
    import FreeCAD
    import Part

    from freecad.blend import bridge

    _part, _holes, shape, along = _through("through")
    assert bridge.rejoined(shape, [(along(shape)[0], 1.5)]) is None
    boss = Part.makeBox(20, 20, 20).fuse(Part.makeCylinder(1, 3, FreeCAD.Vector(10, 0, 20)))
    pieces = [e for e in boss.Edges if abs(e.BoundBox.YMax) < 1e-6
              and abs(e.BoundBox.ZMin - 20) < 1e-6 and abs(e.BoundBox.ZMax - 20) < 1e-6]
    assert bridge.rejoined(boss, [(p, 1.5) for p in pieces]) is None


def test_expand_puts_the_fillet_before_a_hole_through_the_edge(doc):
    import FreeCAD

    from freecad.blend import advanced, feature

    box = doc.addObject("Part::Box", "Box")
    box.Length = box.Width = box.Height = 20
    hole = doc.addObject("Part::Cylinder", "Hole")
    hole.Radius, hole.Height = 1, 20
    hole.Placement.Base = FreeCAD.Vector(10, 0, 0)
    cut = doc.addObject("Part::Cut", "Cut")
    cut.Base, cut.Tool = box, hole
    doc.recompute()
    pieces = [e for e in cut.Shape.Edges if abs(e.BoundBox.YMax) < 1e-6
              and abs(e.BoundBox.ZMin - 20) < 1e-6 and abs(e.BoundBox.ZMax - 20) < 1e-6]
    assert len(pieces) == 2
    blend = advanced.create(doc, cut, [(e, 1.5) for e in pieces])
    assert blend.Strategy == "rejoined" and blend.BridgeNote.startswith("R1")
    volume = blend.Shape.Volume

    result, why = feature.expand(blend)
    assert why is None and result is cut
    assert cut.Base.TypeId == "Part::Fillet" and len(cut.Base.Edges) == 1
    assert cut.Shape.Volume == pytest.approx(volume, abs=1e-3)


def _by_foot(kind):
    """A wall on a plate, a feature by the wall's foot, the foot, and the
    feature as a tool reaching up past where a 1.5 mm fillet would be."""
    import FreeCAD
    import Part

    v = FreeCAD.Vector
    box = Part.makeBox(20, 20, 20)
    foot = Part.makeBox(30, 30, 3).fuse(Part.makeBox(30, 5, 15, v(0, 10, 3))).removeSplitter()
    base, tool, op, y, z = {
        "hole": (foot, Part.makeCylinder(0.6, 10, v(15, 9.0, -1)), "cut", 10, 3),
        "blind": (foot, Part.makeCylinder(0.6, 3, v(15, 9.0, 1.5)), "cut", 10, 3),
        "pocket": (foot, Part.makeBox(3, 1, 3, v(14, 8.2, 2)), "cut", 10, 3),
        "wall": (foot, Part.makeCylinder(0.6, 10, v(15, 5, 4.0), v(0, 1, 0)), "cut", 10, 3),
        "far": (foot, Part.makeCylinder(0.6, 10, v(15, 6.0, -1)), "cut", 10, 3),
        "boss": (foot, Part.makeCylinder(0.6, 3, v(15, 9.0, 3)), "fuse", 10, 3),
        "convex-hole": (box, Part.makeCylinder(0.6, 30, v(10, 1.0, -5)), "cut", 0, 20),
        "convex-boss": (box, Part.makeCylinder(0.6, 3, v(10, 1.0, 20)), "fuse", 0, 20),
    }[kind]

    def along(shape):
        return [e for e in shape.Edges if abs(e.BoundBox.YMin - y) < 1e-6
                and abs(e.BoundBox.YMax - y) < 1e-6 and abs(e.BoundBox.ZMin - z) < 1e-6
                and abs(e.BoundBox.ZMax - z) < 1e-6]

    # A blind hole's tool stops at the plate's top here, so the real part is
    # cut from a tool that ends there; the reference's goes on up.
    shape = getattr(base, op)(tool if kind != "blind" else Part.makeCylinder(
        0.6, 1.5, v(15, 9.0, 1.5))).removeSplitter()
    if kind == "pocket":
        shape = base.cut(Part.makeBox(3, 1, 1, v(14, 8.2, 2)))
    stock = getattr(base.makeFillet(1.5, along(base)), op)(tool).removeSplitter()
    return shape, along, stock


@pytest.mark.parametrize("kind, recipe", [
    ("hole", "bridge_r1"), ("blind", "bridge_r1"), ("pocket", "bridge_r1"),
    ("wall", "bridge_r1"), ("far", "all_at_once"), ("boss", "surface_built"),
    ("convex-hole", "surface_built"), ("convex-boss", "surface_built")])
def test_a_concave_blend_by_a_hole_leaves_it_open(kind, recipe):
    """As if the round came first and the hole after, right through it: the
    surface builder would lay the fillet over the hole's mouth like a lid.
    The rest (a convex blend, a boss, a hole out of reach) it builds right."""
    from freecad.blend import strategies

    shape, along, stock = _by_foot(kind)
    result, attempts = strategies.solve(shape, [(e, 1.5) for e in along(shape)])
    assert result is not None and attempts[-1].name == recipe
    assert result.isValid()
    assert result.Volume == pytest.approx(stock.Volume, abs=1e-3)
    assert len(result.Faces) == len(stock.Faces)


@pytest.mark.parametrize("section", ["circular", "g2"])
def test_laws_and_g2_by_a_hole_leave_it_open(section):
    import FreeCAD

    from freecad.blend import strategies
    from freecad.blend.geometry import Law

    shape, along, _stock = _by_foot("hole")
    law = Law([(0, 1.2), (1, 1.8)]) if section == "circular" else Law([(0, 1.5)], "g2")
    result, attempts = strategies.solve(shape, [(e, law) for e in along(shape)])
    assert result is not None and attempts[-1].name == "bridge_r1"
    assert result.isValid()
    # Just over the plate, in the hole (r 0.6 about y=9) and in the fillet
    # (outside its rolling ball, about y=8.5, z=4.5): open, where beside the
    # hole it is filled.
    assert not result.isInside(FreeCAD.Vector(15, 9.5, 3.2), 1e-7, True)
    assert result.isInside(FreeCAD.Vector(13, 9.5, 3.2), 1e-7, True)


@pytest.mark.parametrize("x", [15.0, 16.4, 4.1])
def test_a_small_hole_between_stations_is_found(x):
    """Stations are 2.8 mm apart on this 30 mm foot; a 1.2 mm hole between
    two of them is found by the station opposite its rim."""
    import FreeCAD
    import Part

    from freecad.blend import diagnosis

    v = FreeCAD.Vector
    foot = Part.makeBox(30, 30, 3).fuse(Part.makeBox(30, 5, 15, v(0, 10, 3))).removeSplitter()
    shape = foot.cut(Part.makeCylinder(0.6, 10, v(x, 9.0, -1)))
    edge = [e for e in shape.Edges if abs(e.BoundBox.YMin - 10) < 1e-6
            and abs(e.BoundBox.YMax - 10) < 1e-6 and abs(e.BoundBox.ZMax - 3) < 1e-6][0]
    item = diagnosis.diagnose(shape, [(edge, 1.5)])[0]
    assert item.kind == diagnosis.OBSTACLE
    assert item.fit == pytest.approx(0.4)
    assert _station_point_x(item) == pytest.approx(x, abs=1e-6)


def _station_point_x(item):
    from freecad.blend import diagnosis

    return diagnosis._station_point(item.edge, item.where).x


def test_a_boss_root_by_a_hole_leaves_it_open():
    """A curved foot: its stations missed the hole, so nothing was tried
    but OCCT (invalid) and the surface builder (a lid, and it did not close)."""
    import FreeCAD
    import Part

    from freecad.blend import strategies

    v = FreeCAD.Vector
    base = Part.makeBox(30, 30, 3).fuse(Part.makeCylinder(5, 10, v(15, 15, 3))).removeSplitter()
    hole = Part.makeCylinder(0.5, 10, v(15, 9.2, -1))
    shape = base.cut(hole)

    def root(s):
        return [e for e in s.Edges if e.Curve.TypeId == "Part::GeomCircle"
                and abs(e.BoundBox.ZMax - 3) < 1e-9 and e.Curve.Radius > 4.9]

    result, attempts = strategies.solve(shape, [(e, 1.5) for e in root(shape)])
    assert result is not None and attempts[-1].name == "bridge_r1"
    stock = base.makeFillet(1.5, root(base)).cut(hole)
    assert result.isValid()
    assert result.Volume == pytest.approx(stock.Volume, abs=1e-3)
    assert len(result.Faces) == len(stock.Faces)


def test_a_blend_too_big_for_a_chamfer_rolls_over_it_onto_the_top():
    """The lower edge of a 1 mm chamfer at 4: the ball, held on the side, comes
    to rest tangent to the top, so the chamfer goes and the result is the
    unchamfered block's own fillet."""
    import Part

    shape, specs, result, attempts = _solve("chamfer-lower-edge-oversized")
    assert result is not None and attempts[-1].name == "bridge_across"
    block = Part.makeBox(20, 30, 10)
    edge = [e for e in block.Edges if abs(e.BoundBox.XMin - 20) < 1e-6
            and abs(e.BoundBox.XMax - 20) < 1e-6 and abs(e.BoundBox.ZMin - 10) < 1e-6]
    expected = block.makeFillet(4.0, edge)
    assert result.isValid()
    assert result.Volume == pytest.approx(expected.Volume, abs=1e-4)
    assert len(result.Faces) == len(expected.Faces)
    assert result.cut(shape).Volume < 1e-9


def test_a_wall_foot_on_stairs_rolls_over_the_treads_to_a_nose():
    """At 3, held on the wall, the ball clears the first tread's nose and rests
    on the second's, (19, 6.3): a centre 3 from both, at x = 20."""
    import math

    shape, specs, result, attempts = _solve("wall-foot-on-stairs")
    assert result is not None and attempts[-1].name == "bridge_across"
    assert result.isValid()
    assert shape.cut(result).Volume < 1e-9   # concave: only added
    height = 6.3 + math.sqrt(9 - 1)           # the centre's, and the wall's tangent
    corners = [(17, height), (17, 6.6), (18, 6.6), (18, 6.3), (19, 6.3)]
    polygon = 0.5 * abs(sum(x1 * z2 - x2 * z1 for (x1, z1), (x2, z2)
                            in zip(corners, corners[1:] + corners[:1], strict=True)))
    chord = math.hypot(19 - 17, 6.3 - height)
    angle = 2 * math.asin(chord / 6)
    segment = 4.5 * (angle - math.sin(angle))  # the ball's bulge into it
    assert result.cut(shape).Volume == pytest.approx(30 * (polygon - segment), rel=1e-6)


def test_the_roll_needs_the_same_outline_along_the_edge():
    """A chamfer along part of the edge only: no one profile, so no roll."""
    import Part

    from freecad.blend import bridge, geometry

    block = Part.makeBox(20, 30, 10).cut(
        Part.makeBox(5, 15, 5, Part.Vertex(17, 0, 7).Point))
    edge = next(e for e in block.Edges if abs(e.BoundBox.XMin - 20) < 1e-6
                and abs(e.BoundBox.XMax - 20) < 1e-6 and abs(e.BoundBox.ZMin - 7) < 1e-6)
    holder = next(f for f in geometry.adjacent_faces(block, edge)
                  if abs(f.BoundBox.XMin - 20) < 1e-6 and abs(f.BoundBox.XMax - 20) < 1e-6)
    assert bridge.across_profile(block, edge, holder, 4.0) is None

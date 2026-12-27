# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Face-to-face blends: a rolling ball between two faces sharing no edge."""
import pytest


def _box():
    import Part

    return Part.makeBox(20, 10, 10)


def _top_back(shape):
    return [e for e in shape.Edges if e.BoundBox.ZMin > 9.9 and e.BoundBox.YMin > 9.9][0]


def _facing(shape, x, y, z, low=None):
    """The flat faces whose normal is (x, y, z), lowest first along it."""
    import FreeCAD

    from freecad.blend import face_blend

    n = FreeCAD.Vector(x, y, z)
    found = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomPlane"
             and face_blend._normal(f).getAngle(n) < 1e-6]
    return sorted(found, key=lambda f: f.CenterOfMass.dot(n))


def _chamfered(distance=1.0):
    box = _box()
    return box.makeChamfer(distance, [_top_back(box)])


def _l_inside_chamfer(distance=1.0):
    import Part

    l_shape = Part.makeBox(20, 10, 2).fuse(Part.makeBox(20, 2, 10)).removeSplitter().Solids[0]
    crook = [e for e in l_shape.Edges if abs(e.BoundBox.ZMin - 2) < 1e-6
             and abs(e.BoundBox.YMin - 2) < 1e-6 and e.BoundBox.XLength > 1][0]
    return l_shape, crook, l_shape.makeChamfer(distance, [crook])


def _clean(shape):
    shape.check(True)
    return shape.isValid() and len(shape.Solids) == 1


@pytest.mark.parametrize("radius", [1.0, 2.0, 3.0])
def test_a_chamfer_rounded_over_is_occts_round_on_the_sharp_edge(radius):
    from freecad.blend import face_blend

    part = _chamfered(1.0)
    result = face_blend.blend(part, [_facing(part, 0, 0, 1)[-1], _facing(part, 0, 1, 0)[-1]],
                              radius)
    assert _clean(result)
    box = _box()
    assert result.Volume == pytest.approx(box.makeFillet(radius, [_top_back(box)]).Volume,
                                          abs=1e-9)


@pytest.mark.parametrize("radius", [1.0, 2.0])
def test_an_inside_chamfer_rounded_is_occts_inside_round(radius):
    from freecad.blend import face_blend

    l_shape, crook, part = _l_inside_chamfer(1.0)
    floor = [f for f in _facing(part, 0, 0, 1) if abs(f.BoundBox.ZMin - 2) < 1e-6][0]
    wall = [f for f in _facing(part, 0, 1, 0) if abs(f.BoundBox.YMin - 2) < 1e-6][0]
    result = face_blend.blend(part, [floor, wall], radius)
    assert _clean(result)
    assert result.Volume == pytest.approx(l_shape.makeFillet(radius, [crook]).Volume, abs=1e-9)


def test_two_facets_between_the_faces_go():
    import FreeCAD
    import Part

    from freecad.blend import face_blend

    V = FreeCAD.Vector
    outline = Part.makePolygon([V(0, 0, 0), V(0, 10, 0), V(0, 10, 8), V(0, 9.5, 9.5),
                                V(0, 8, 10), V(0, 0, 10), V(0, 0, 0)])
    part = Part.Face(outline).extrude(V(20, 0, 0))
    result = face_blend.blend(part, [_facing(part, 0, 0, 1)[-1], _facing(part, 0, 1, 0)[-1]],
                              3.0)
    assert _clean(result)
    box = _box()
    assert result.Volume == pytest.approx(box.makeFillet(3.0, [_top_back(box)]).Volume,
                                          abs=1e-9)


def test_a_sharp_tip_at_sixty_degrees():
    import FreeCAD
    import Part

    from freecad.blend import face_blend

    V = FreeCAD.Vector
    prism = Part.Face(Part.makePolygon([V(0, 0, 0), V(0, 20, 0), V(0, 10, 10 * 3 ** 0.5),
                                        V(0, 0, 0)])).extrude(V(10, 0, 0))
    tip = [e for e in prism.Edges if e.BoundBox.ZMin > 17]
    part = prism.makeChamfer(1.0, tip)
    sides = [f for f in part.Faces if f.BoundBox.ZMax > 15 and f.BoundBox.ZMin < 1
             and abs(face_blend._normal(f).x) < 1e-9]
    result = face_blend.blend(part, sides, 2.0)
    assert _clean(result)
    assert result.Volume == pytest.approx(prism.makeFillet(2.0, tip).Volume, abs=1e-9)


@pytest.mark.parametrize("size", ["bulge", "g2"])
def test_a_law_or_g2_is_the_edge_blend_on_the_sharp_edge(size):
    from freecad.blend import face_blend, surface
    from freecad.blend.geometry import G2, Law

    law = Law([(0, 2), (0.5, 3), (1, 2)]) if size == "bulge" else Law([(0, 2)], G2)
    part = _chamfered(1.0)
    result = face_blend.blend(part, [_facing(part, 0, 0, 1)[-1], _facing(part, 0, 1, 0)[-1]],
                              law)
    assert _clean(result)
    box = _box()
    assert result.Volume == pytest.approx(
        surface.surface_built(box, [(_top_back(box), law)]).Volume, abs=1e-4)


@pytest.mark.parametrize("case, words", [
    ("adjacent", "share an edge"),
    ("parallel", "parallel"),
    ("too small", "does not reach"),
    ("curved", "only flat, cylindrical, conical, spherical and toroidal"),
])
def test_what_is_refused_says_why(case, words):
    import FreeCAD
    import Part

    from freecad.blend import face_blend

    part = _chamfered(1.0)
    top, back = _facing(part, 0, 0, 1)[-1], _facing(part, 0, 1, 0)[-1]
    faces, size = [top, back], 0.5
    if case == "adjacent":
        part = _box()
        faces, size = [_facing(part, 0, 0, 1)[-1], _facing(part, 0, 1, 0)[-1]], 1.0
    elif case == "parallel":
        faces, size = [top, _facing(part, 0, 0, -1)[0]], 1.0
    elif case == "curved":
        # A loft from a circle to a smaller one off centre: a B-spline side.
        low = Part.Wire(Part.makeCircle(5))
        high = Part.Wire(Part.makeCircle(3, FreeCAD.Vector(1, 0, 6)))
        part = Part.makeLoft([low, high], True, False)
        side = [f for f in part.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
        top = [f for f in part.Faces if f.Surface.TypeId == "Part::GeomPlane"
               and f.BoundBox.ZMin > 5]
        faces, size = side[:1] + top, 1.0
    with pytest.raises(face_blend.NotBuildable, match=words):
        face_blend.plan(part, faces, size)
    result, message = face_blend.solve(part, faces, size)
    assert result is None and words in message


def _chamfered_box(doc):
    box = doc.addObject("Part::Box", "Box")
    box.Length, box.Width, box.Height = 20, 10, 10
    doc.recompute()
    index = next(i for i, e in enumerate(box.Shape.Edges, start=1)
                 if e.isSame(_top_back(box.Shape)))
    chamfer = doc.addObject("Part::Chamfer", "Chamfer")
    chamfer.Base = box
    chamfer.Edges = [(index, 1.0, 1.0)]
    doc.recompute()
    return box, chamfer


def _names(shape, faces):
    return ["Face%d" % next(i for i, f in enumerate(shape.Faces, start=1) if f.isSame(face))
            for face in faces]


def test_a_face_blend_is_parametric(doc):
    from freecad.blend import advanced

    box, chamfer = _chamfered_box(doc)
    shape = chamfer.Shape
    names = _names(shape, [_facing(shape, 0, 0, 1)[-1], _facing(shape, 0, 1, 0)[-1]])
    blend = advanced.create_faces(doc, chamfer, names, 2.0)
    assert blend.Kind == "Face to face"
    assert _clean(blend.Shape)
    assert blend.Strategy == "face_to_face"
    assert "Blended face to face" in blend.Diagnostics
    sharp = _box()
    expected = sharp.makeFillet(2.0, [_top_back(sharp)]).Volume
    assert blend.Shape.Volume == pytest.approx(expected, abs=1e-9)

    box.Length = 30
    doc.recompute()
    longer = box.Shape.makeFillet(2.0, [_top_back(box.Shape)]).Volume
    assert blend.Shape.Volume == pytest.approx(longer, abs=1e-9)


def test_a_face_blend_that_does_not_fit_fails_loudly(doc):
    from freecad.blend import advanced

    _, chamfer = _chamfered_box(doc)
    shape = chamfer.Shape
    names = _names(shape, [_facing(shape, 0, 0, 1)[-1], _facing(shape, 0, 1, 0)[-1]])
    blend = advanced.create_faces(doc, chamfer, names, 0.5)
    assert "does not reach" in blend.Diagnostics
    assert not blend.isValid()


def test_a_face_blend_keeps_a_law_and_g2(doc):
    from freecad.blend import advanced, face_panel
    from freecad.blend.geometry import G2, Law

    _, chamfer = _chamfered_box(doc)
    shape = chamfer.Shape
    names = _names(shape, [_facing(shape, 0, 0, 1)[-1], _facing(shape, 0, 1, 0)[-1]])
    blend = advanced.create_faces(doc, chamfer, names, Law([(0, 2), (0.5, 3), (1, 2)], G2))
    size = advanced.face_size(blend)
    assert size.section == G2 and size.points == [(0, 2), (0.5, 3), (1, 2)]
    assert _clean(blend.Shape)
    model = face_panel.model_for(blend)
    assert model.section == G2 and model.law_text == "0:2, 0.5:3, 1:2"
    ok, text = model.check()
    assert ok, text


def test_the_face_model_checks_without_qt(doc):
    from freecad.blend import face_panel

    _, chamfer = _chamfered_box(doc)
    shape = chamfer.Shape
    names = _names(shape, [_facing(shape, 0, 0, 1)[-1], _facing(shape, 0, 1, 0)[-1]])
    model = face_panel.FaceModel(chamfer, names, 0.5)
    ok, text = model.check()
    assert not ok and "does not reach" in text
    model.radius = 2.0
    assert model.check()[0]
    model.law_text = "0:2, oops"
    ok, text = model.check()
    assert not ok and "does not read" in text


# -- curved faces ------------------------------------------------------------

def _circles(shape, z):
    return [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.BoundBox.ZMin - z) < 1e-6 and abs(e.BoundBox.ZMax - z) < 1e-6]


def _of(shape, kind, test=lambda f: True):
    return [f for f in shape.Faces if f.Surface.TypeId == "Part::Geom" + kind and test(f)]


def _flat_at(z):
    return lambda f: abs(f.BoundBox.ZMin - z) < 1e-6 and abs(f.BoundBox.ZMax - z) < 1e-6


def _revolved_case(case):
    """``(sharp part, its edge, the part chamfered there, the two faces)``."""
    import FreeCAD
    import Part

    V = FreeCAD.Vector
    if case == "boss rim":
        sharp = Part.makeCylinder(5, 10)
        edges = _circles(sharp, 10)
        part = sharp.makeChamfer(1.0, edges)
        faces = [_of(part, "Plane", _flat_at(10))[0], _of(part, "Cylinder")[0]]
    elif case == "hole rim":
        sharp = Part.makeBox(30, 30, 10).cut(Part.makeCylinder(5, 10, V(15, 15, 0)))
        edges = _circles(sharp, 10)
        part = sharp.makeChamfer(1.0, edges)
        faces = [_of(part, "Plane", _flat_at(10))[0], _of(part, "Cylinder")[0]]
    elif case == "boss root":
        sharp = Part.makeBox(30, 30, 5).fuse(
            Part.makeCylinder(5, 10, V(15, 15, 5))).removeSplitter().Solids[0]
        edges = _circles(sharp, 5)
        part = sharp.makeChamfer(1.0, edges)
        faces = [_of(part, "Plane", _flat_at(5))[0], _of(part, "Cylinder")[0]]
    else:  # a frustum's top rim
        sharp = Part.makeCone(6, 4, 10)
        edges = _circles(sharp, 10)
        part = sharp.makeChamfer(1.0, edges)
        faces = [_of(part, "Plane", _flat_at(10))[0],
                 _of(part, "Cone", lambda f: f.BoundBox.ZMin < 1)[0]]
    return sharp, edges, part, faces


@pytest.mark.parametrize("case, radius", [
    ("boss rim", 1.0), ("boss rim", 2.0), ("hole rim", 1.0), ("hole rim", 2.0),
    ("boss root", 1.0), ("boss root", 2.0),
    # At the frustum's 101-degree rim an r 1 ball touches the cone 0.82 from
    # the corner, inside the 1 mm chamfer: refused, rightly.
    ("frustum rim", 2.0)])
def test_about_an_axis_it_is_occts_round_on_the_sharp_rim(case, radius):
    from freecad.blend import face_blend

    sharp, edges, part, faces = _revolved_case(case)
    result = face_blend.blend(part, faces, radius)
    assert _clean(result)
    assert result.Volume == pytest.approx(sharp.makeFillet(radius, edges).Volume, abs=1e-9)


def test_about_an_axis_g2_builds():
    from freecad.blend import face_blend
    from freecad.blend.geometry import G2, Law

    _, _, part, faces = _revolved_case("boss rim")
    assert _clean(face_blend.blend(part, faces, Law([(0, 2)], G2)))


def _d():
    import FreeCAD
    import Part

    cylinder = Part.makeCylinder(10, 10)
    box = Part.makeBox(20, 20, 10, FreeCAD.Vector(-10, 0, 0))
    return cylinder.common(box).removeSplitter().Solids[0]


def _extruded_case(case):
    import FreeCAD
    import Part

    from freecad.blend import surface

    if case == "d seam":
        sharp = _d()
        edges = [e for e in sharp.Edges if surface.along(sharp, e)][:1]
        part = sharp.makeChamfer(1.0, edges)
        faces = [_of(part, "Plane", lambda f: f.BoundBox.YMax < 1e-6)[0],
                 _of(part, "Cylinder")[0]]
    else:  # the seam of a D-shaped pocket, concave
        sharp = Part.makeBox(40, 40, 15).cut(
            _d().translate(FreeCAD.Vector(20, 15, 5))).Solids[0]
        edges = [e for e in sharp.Edges if surface.along(sharp, e)][:1]
        part = sharp.makeChamfer(1.0, edges)
        faces = [_of(part, "Plane", lambda f: abs(f.BoundBox.YMin - 15) < 1e-6
                     and abs(f.BoundBox.YMax - 15) < 1e-6)[0], _of(part, "Cylinder")[0]]
    return sharp, edges, part, faces


@pytest.mark.parametrize("case", ["d seam", "pocket seam"])
@pytest.mark.parametrize("radius", [1.0, 2.0])
def test_running_one_way_it_is_occts_round_on_the_sharp_seam(case, radius):
    from freecad.blend import face_blend

    sharp, edges, part, faces = _extruded_case(case)
    result = face_blend.blend(part, faces, radius)
    assert _clean(result)
    assert result.Volume == pytest.approx(sharp.makeFillet(radius, edges).Volume, abs=1e-9)


def test_between_two_cylinders_running_one_way():
    import FreeCAD
    import Part

    from freecad.blend import face_blend

    V = FreeCAD.Vector
    lens = Part.makeCylinder(10, 10).common(
        Part.makeCylinder(10, 10, V(12, 0, 0))).removeSplitter().Solids[0]
    tip = [e for e in lens.Edges if e.Curve.TypeId == "Part::GeomLine"
           and e.BoundBox.YMax < 0][0]
    flattened = lens.cut(Part.makeBox(4, 4, 12, V(4, -11, -1))).removeSplitter().Solids[0]
    walls = [f for f in flattened.Faces if f.Surface.TypeId == "Part::GeomCylinder"]
    assert len(walls) == 2
    result = face_blend.blend(flattened, walls, 2.0)
    assert _clean(result)
    assert result.Volume == pytest.approx(lens.makeFillet(2.0, [tip]).Volume, abs=1e-5)


@pytest.mark.parametrize("case, words", [
    ("law about an axis", "ends at a different size"),
    ("frustum at r 1", "runs off one of the faces"),
    ("tilted", "neither share an axis nor run the same way"),
    ("the rim itself", "share an edge"),
])
def test_curved_refusals_say_why(case, words):
    import FreeCAD
    import Part

    from freecad.blend import face_blend
    from freecad.blend.geometry import Law

    if case == "law about an axis":
        _, _, part, faces = _revolved_case("boss rim")
        size = Law([(0, 1), (1, 2)])
    elif case == "frustum at r 1":
        _, _, part, faces = _revolved_case("frustum rim")
        size = 1.0
    elif case == "tilted":
        part = Part.makeCylinder(5, 10).cut(
            Part.makeBox(20, 20, 20, FreeCAD.Vector(-10, -10, 8)).rotate(
                FreeCAD.Vector(0, 0, 8), FreeCAD.Vector(1, 0, 0), 20))
        part = part.cut(Part.makeBox(20, 2, 20, FreeCAD.Vector(-10, -6, -1)))
        faces = [_of(part, "Plane", lambda f: f.BoundBox.ZMax > 7)[0],
                 _of(part, "Cylinder")[0]]
        size = 1.0
    else:
        part = Part.makeCylinder(5, 10)
        faces = [_of(part, "Plane", _flat_at(10))[0], _of(part, "Cylinder")[0]]
        size = 1.0
    with pytest.raises(face_blend.NotBuildable, match=words):
        face_blend.plan(part, faces, size)


# -- laws on curved faces ------------------------------------------------------

@pytest.mark.parametrize("case", ["boss rim", "hole rim", "boss root", "frustum rim"])
def test_a_law_round_an_axis_is_the_edge_blend_on_the_sharp_rim(case):
    from freecad.blend import face_blend, surface
    from freecad.blend.geometry import Law

    law = Law([(0, 1.5), (0.25, 2.0), (1, 1.5)])
    sharp, edges, part, faces = _revolved_case(case)
    result = face_blend.blend(part, faces, law)
    assert _clean(result)
    # Both swept through the same sections, each its own way (measured to
    # within 1e-3 mm^3).
    reference = surface.surface_built(sharp, [(edges[0], law)])
    assert result.Volume == pytest.approx(reference.Volume, abs=2e-3)


def test_a_law_round_an_axis_starts_at_the_seam_and_turns_its_way():
    import Part

    from freecad.blend import face_blend, surface
    from freecad.blend.geometry import Law

    # Lopsided, so begun elsewhere or turned the other way it lies 0.3 mm off.
    law = Law([(0, 1.5), (0.25, 2.0), (1, 1.5)])
    sharp, edges, part, faces = _revolved_case("boss rim")
    result = face_blend.blend(part, faces, law)
    reference = surface.surface_built(sharp, [(edges[0], law)])
    worst = 0.0
    for face in reference.Faces:
        if face.Surface.TypeId in ("Part::GeomPlane", "Part::GeomCylinder"):
            continue
        u0, u1, v0, v1 = face.ParameterRange
        for i in range(1, 8):
            for j in range(1, 4):
                point = face.valueAt(u0 + (u1 - u0) * i / 8, v0 + (v1 - v0) * j / 4)
                worst = max(worst, result.distToShape(Part.Vertex(point))[0])
    assert worst < 3e-3


def test_a_g2_law_round_an_axis_is_the_edge_blend():
    from freecad.blend import face_blend, surface
    from freecad.blend.geometry import G2, Law

    law = Law([(0, 1.5), (0.5, 2.5), (1, 1.5)], G2)
    sharp, edges, part, faces = _revolved_case("hole rim")
    result = face_blend.blend(part, faces, law)
    assert _clean(result)
    reference = surface.surface_built(sharp, [(edges[0], law)])
    assert result.Volume == pytest.approx(reference.Volume, abs=1e-6)


def _swept_on_sharp(case, law):
    """The wedge swept through the same sections, cut from (fused on) the
    sharp part: what the blend must come to."""
    import Part

    from freecad.blend import face_blend, surface

    sharp, _, part, faces = _extruded_case(case)
    pair = face_blend.plan(part, faces, law)
    count = face_blend.STATIONS
    sections = [pair.maker(pair.start + (pair.end - pair.start) * (i / count),
                           list(pair.normals), law.at(i / count), pair.convex, law.section)
                for i in range(count + 1)]
    wedge = face_blend._solid(surface._sweep_piece(
        Part.LineSegment(pair.start, pair.end).toShape(), pair.normals[0], sections))
    return sharp.cut(wedge) if pair.convex else sharp.fuse(wedge)


@pytest.mark.parametrize("points", [
    [(0, 1.0), (1, 2.0)], [(0, 1.0), (0.5, 2.0), (1, 1.5)], [(0, 2.0), (0.5, 1.0), (1, 2.0)]])
def test_a_law_running_one_way_is_the_swept_ball_on_the_sharp_seam(points):
    from freecad.blend import face_blend
    from freecad.blend.geometry import Law

    law = Law(points)
    changes = []
    for case in ("d seam", "pocket seam"):
        _, _, part, faces = _extruded_case(case)
        result, message = face_blend.solve(part, faces, law)
        assert result is not None, message
        assert _clean(result)
        reference = _swept_on_sharp(case, law)
        if case == "d seam":  # the pocket's plain reference fails BOP now and then
            assert result.Volume == pytest.approx(reference.Volume, abs=1e-6)
        changes.append(result.Volume - part.Volume)
    # The pocket is the D's mould: what one loses the other gains (to the
    # fuzzy value, where the pocket needed it).
    assert changes[0] == pytest.approx(-changes[1], abs=1e-3)


def test_a_steep_law_one_way_comes_out_sound_fuzzy():
    from freecad.blend import face_blend
    from freecad.blend.geometry import Law

    law = Law([(0, 1.0), (0.4, 2.5), (1, 1.0)])
    changes = []
    for case in ("d seam", "pocket seam"):
        _, _, part, faces = _extruded_case(case)
        result, message = face_blend.solve(part, faces, law)
        assert result is not None, message
        changes.append(result.Volume - part.Volume)
    assert changes[0] == pytest.approx(-changes[1], abs=1e-3)


# -- G2 running one way --------------------------------------------------------

def _lens():
    import FreeCAD
    import Part

    V = FreeCAD.Vector
    lens = Part.makeCylinder(10, 10).common(
        Part.makeCylinder(10, 10, V(12, 0, 0))).removeSplitter().Solids[0]
    flattened = lens.cut(Part.makeBox(4, 4, 12, V(4, -11, -1))).removeSplitter().Solids[0]
    return flattened, [f for f in flattened.Faces if f.Surface.TypeId == "Part::GeomCylinder"]


@pytest.mark.parametrize("case", ["d seam", "pocket seam", "lens"])
def test_g2_running_one_way_meets_each_face_with_its_curvature(case):
    import Part

    from freecad.blend import face_blend
    from freecad.blend.geometry import G2, Law

    part, faces = _lens() if case == "lens" else _extruded_case(case)[2:]
    law = Law([(0, 2.0)], G2)
    pair = face_blend.plan(part, faces, law)
    bend = pair.maker(pair.start, list(pair.normals), 2.0, pair.convex, G2).Edges[2]
    curve = bend.Curve
    for u, end in ((curve.FirstParameter, bend.Vertexes[0].Point),
                   (curve.LastParameter, bend.Vertexes[-1].Point)):
        face = min(faces, key=lambda f: f.Surface.toShape().distToShape(Part.Vertex(end))[0])
        assert face.Surface.toShape().distToShape(Part.Vertex(end))[0] < 1e-9
        wanted = 1 / face.Surface.Radius if face.Surface.TypeId == "Part::GeomCylinder" else 0
        assert curve.curvature(u) == pytest.approx(wanted, abs=1e-9)
    assert _clean(face_blend.blend(part, faces, law))


@pytest.mark.parametrize("points", [[(0, 2.0)], [(0, 1.5), (1, 2.0)],
                                    [(0, 2.0), (0.5, 1.5), (1, 2.0)]])
def test_g2_running_one_way_the_pocket_is_the_ds_mould(points):
    from freecad.blend import face_blend
    from freecad.blend.geometry import G2, Law

    changes = []
    for case in ("d seam", "pocket seam"):
        _, _, part, faces = _extruded_case(case)
        result, message = face_blend.solve(part, faces, Law(points, G2))
        assert result is not None, message
        changes.append(result.Volume - part.Volume)
    assert changes[0] < 0
    assert changes[0] == pytest.approx(-changes[1], abs=1e-3)


def test_a_cut_that_takes_nothing_off_is_not_taken():
    from freecad.blend import face_blend
    from freecad.blend.geometry import G2, Law

    # Plain, this cut took nothing off and the sound result was the sharp D:
    # the chamfer filled in, nothing rounded.
    _, _, part, faces = _extruded_case("d seam")
    result, message = face_blend.solve(part, faces, Law([(0, 1.5), (0.5, 2.0), (1, 1.8)], G2))
    assert result is not None, message
    assert result.Volume < part.Volume - 1


# -- spheres and tori ----------------------------------------------------------

def _round_edges(shape, test):
    return [e for e in shape.Edges if not e.Degenerated
            and e.Curve.TypeId == "Part::GeomCircle" and test(e)]


def _largest(shape, kind, test=lambda f: True):
    return max(_of(shape, kind, test), key=lambda f: f.Area)


def _sphere_case(case):
    """``(sharp part, its edges, the part chamfered 0.3 there, the two
    faces)``: at these wide corners an r 1 ball touches inside a 1 mm
    chamfer, rightly refused."""
    import FreeCAD
    import Part

    V = FreeCAD.Vector
    if case == "cap rim":  # a plane and a sphere, convex
        sharp = Part.makeSphere(10).common(
            Part.makeBox(30, 30, 15, V(-15, -15, 5))).removeSplitter().Solids[0]
        edges = _round_edges(sharp, lambda e: abs(e.BoundBox.ZMax - 5) < 1e-6)
        pick = [("Plane", lambda f: True), ("Sphere", lambda f: True)]
    elif case == "dome cap":  # a cylinder and a sphere, convex
        sharp = Part.makeCylinder(5, 12).common(
            Part.makeSphere(8, V(0, 0, 4))).removeSplitter().Solids[0]
        edges = _round_edges(sharp, lambda e: e.BoundBox.ZMin > 5)
        pick = [("Cylinder", lambda f: True), ("Sphere", lambda f: True)]
    elif case == "dome root":  # a cylinder and a sphere, concave
        sharp = Part.makeCylinder(5, 10).fuse(
            Part.makeSphere(8, V(0, 0, 14))).removeSplitter().Solids[0]
        edges = _round_edges(sharp, lambda e: 5 < e.BoundBox.ZMax < 9
                             and abs(e.Curve.Radius - 5) < 1e-6)
        pick = [("Cylinder", lambda f: True), ("Sphere", lambda f: True)]
    elif case == "ball in box":  # a plane and a sphere off the part's axes
        sharp = Part.makeBox(30, 30, 10).fuse(
            Part.makeSphere(5, V(12, 14, 8))).removeSplitter().Solids[0]
        edges = _round_edges(sharp, lambda e: abs(e.BoundBox.ZMax - 10) < 1e-6)
        pick = [("Plane", _flat_at(10)), ("Sphere", lambda f: True)]
    elif case == "snowman":  # two spheres, about the line through their centres
        sharp = Part.makeSphere(10).fuse(
            Part.makeSphere(5, V(0, 0, 12))).removeSplitter().Solids[0]
        edges = _round_edges(sharp, lambda e: abs(e.Curve.Radius - 5) > 0.1
                             and abs(e.Curve.Radius - 10) > 0.1)
        pick = None
    else:  # a torus cut flat
        sharp = Part.makeTorus(10, 3).common(
            Part.makeBox(40, 40, 10, V(-20, -20, -9))).removeSplitter().Solids[0]
        edges = _round_edges(sharp, lambda e: abs(e.BoundBox.ZMax - 1) < 1e-6
                             and e.Curve.Radius > 10)
        pick = [("Plane", _flat_at(1)), ("Toroid", lambda f: True)]
    part = sharp.makeChamfer(0.3, edges)
    if pick is None:
        faces = []
        for f in sorted(_of(part, "Sphere"), key=lambda f: -f.Area):
            if all((f.Surface.Center - g.Surface.Center).Length > 1e-6 for g in faces):
                faces.append(f)
    else:
        faces = [_largest(part, kind, test) for kind, test in pick]
    return sharp, edges, part, faces


@pytest.mark.parametrize("case, radius", [
    ("cap rim", 1.0), ("cap rim", 2.0), ("dome cap", 1.0), ("dome cap", 2.0),
    ("dome root", 1.0), ("dome root", 3.0), ("ball in box", 1.0), ("ball in box", 3.0),
    ("snowman", 1.0), ("snowman", 2.0), ("torus flat", 2.0)])
def test_spheres_and_tori_are_occts_round_on_the_sharp_edge(case, radius):
    from freecad.blend import face_blend

    sharp, edges, part, faces = _sphere_case(case)
    result = face_blend.blend(part, faces, radius)
    assert _clean(result)
    # OCCT's own blend against a sphere or torus is a B-spline near the torus
    # (to about 1e-5 mm^3 here); ours is the torus itself (next test).
    assert result.Volume == pytest.approx(sharp.makeFillet(radius, edges).Volume, abs=2e-4)


@pytest.mark.parametrize("case", ["cap rim", "dome root", "ball in box", "snowman"])
def test_a_sphere_blend_is_the_rolling_ball_itself(case):
    import Part

    from freecad.blend import face_blend

    _, _, part, faces = _sphere_case(case)
    pair = face_blend.plan(part, faces, 2.0)
    centre = pair.section(0.0).Edges[2].Curve.Location
    for face in faces:  # the ball's centre is its radius from both surfaces
        gap = face.Surface.toShape().distToShape(Part.Vertex(centre))[0]
        assert gap == pytest.approx(2.0, abs=1e-9)
    point, d = pair.axis
    off = centre - point
    ring = Part.Circle(point + d * off.dot(d), d, (off - d * off.dot(d)).Length).toShape()
    result = face_blend.blend(part, faces, 2.0)
    blends = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomToroid"]
    assert blends
    for f in blends:  # every point of the blend is the radius from the ring
        u0, u1, v0, v1 = f.ParameterRange
        for i in range(1, 6):
            for j in range(1, 4):
                p = f.valueAt(u0 + (u1 - u0) * i / 6, v0 + (v1 - v0) * j / 4)
                assert ring.distToShape(Part.Vertex(p))[0] == pytest.approx(2.0, abs=1e-9)


@pytest.mark.parametrize("case", ["dome cap", "dome root", "ball in box"])
def test_laws_and_g2_round_a_sphere_build(case):
    from freecad.blend import face_blend
    from freecad.blend.geometry import G2, Law

    _, _, part, faces = _sphere_case(case)
    for size in (Law([(0, 1.0), (0.25, 1.5), (1, 1.0)]), Law([(0, 1.5)], G2),
                 Law([(0, 1.0), (0.5, 1.5), (1, 1.0)], G2)):
        result, message = face_blend.solve(part, faces, size)
        assert result is not None, message
    # A law lies between its smallest and largest sizes.
    law = Law([(0, 1.0), (0.25, 1.5), (1, 1.0)])
    volumes = [face_blend.blend(part, faces, s).Volume for s in (1.0, law, 1.5)]
    assert min(volumes[0], volumes[2]) < volumes[1] < max(volumes[0], volumes[2])


@pytest.mark.parametrize("case, words", [
    ("too big for the cap", "does not fit"),
    ("off the axis", "turned about one axis"),
])
def test_sphere_refusals_say_why(case, words):
    import FreeCAD
    import Part

    from freecad.blend import face_blend

    if case == "too big for the cap":
        _, _, part, faces = _sphere_case("cap rim")
        size = 3.0
    else:
        part = Part.makeSphere(8).fuse(Part.makeCylinder(
            2, 20, FreeCAD.Vector(3, 0, 0), FreeCAD.Vector(0, 0, 1))).removeSplitter().Solids[0]
        faces = [_largest(part, "Sphere"), _largest(part, "Cylinder")]
        size = 1.0
    with pytest.raises(face_blend.NotBuildable, match=words):
        face_blend.plan(part, faces, size)

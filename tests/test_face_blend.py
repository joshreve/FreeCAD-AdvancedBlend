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
    ("curved", "only flat faces"),
])
def test_what_is_refused_says_why(case, words):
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
        part = Part.makeCylinder(5, 10)
        faces, size = [part.Faces[0], part.Faces[1]], 1.0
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

# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""AdvancedBlend: parametric, keeps its edges through upstream edits."""
import pytest


def _cut_box(doc):
    import FreeCAD

    box = doc.addObject("Part::Box", "Box")
    box.Length = box.Width = box.Height = 20
    cyl = doc.addObject("Part::Cylinder", "Cyl")
    cyl.Radius, cyl.Height = 2, 20
    cyl.Placement.Base = FreeCAD.Vector(10, 10, 0)
    cut = doc.addObject("Part::Cut", "Cut")
    cut.Base, cut.Tool = box, cyl
    doc.recompute()
    return cut, cyl


def _front_top(shape):
    """Edges along y=0, z=20: one, until the cylinder cuts through it."""
    return [e for e in shape.Edges
            if abs(e.BoundBox.YMin) < 1e-6 and abs(e.BoundBox.YMax) < 1e-6
            and abs(e.BoundBox.ZMin - 20) < 1e-6 and abs(e.BoundBox.ZMax - 20) < 1e-6]


def _rounded_along_front_top(shape, radius):
    """Is there a fillet of ``radius`` along the front top edge?"""
    return any(
        e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Radius - radius) < 1e-6
        and abs(e.Curve.Location.y - radius) < 1e-6
        and abs(e.Curve.Location.z - (20 - radius)) < 1e-6
        for e in shape.Edges)


def test_builds_and_records_how(doc):
    from freecad.blend import advanced

    cut, _ = _cut_box(doc)
    blend = advanced.create(doc, cut, [(_front_top(cut.Shape)[0], 2.0)])

    assert blend.Shape.isValid()
    assert _rounded_along_front_top(blend.Shape, 2.0)
    assert blend.Strategy == "all_at_once"
    assert "Built with" in blend.Diagnostics
    assert len(blend.Fingerprints) == advanced.SAMPLES


def test_follows_its_edge_when_upstream_renumbers(doc):
    import FreeCAD

    from freecad.blend import advanced

    cut, cyl = _cut_box(doc)
    blend = advanced.create(doc, cut, [(_front_top(cut.Shape)[0], 2.0)])
    before = blend.Edges[1][0]

    cyl.Placement.Base = FreeCAD.Vector(0, 10, 0)
    cyl.Radius = 3
    doc.recompute()

    assert blend.Edges[1][0] != before, "the edge should have been renumbered"
    assert blend.Shape.isValid()
    assert _rounded_along_front_top(blend.Shape, 2.0)


def test_finds_both_pieces_when_upstream_splits_its_edge(doc):
    import FreeCAD

    from freecad.blend import advanced

    cut, cyl = _cut_box(doc)
    blend = advanced.create(doc, cut, [(_front_top(cut.Shape)[0], 1.5)])

    cyl.Placement.Base = FreeCAD.Vector(10, 0, 0)  # now cuts through that edge
    doc.recompute()

    assert len(_front_top(cut.Shape)) == 2
    assert "Invalid" not in blend.State, blend.Diagnostics
    assert blend.Shape.isValid()
    assert "split" in blend.Diagnostics
    assert _rounded_along_front_top(blend.Shape, 1.5)


def test_part_fillet_loses_a_split_edge_where_this_does_not(doc):
    """The stock behaviour this feature exists to beat, measured.

    Its link marks the edge missing, so it errors and goes on showing the old
    shape; the index it stores now names a different edge altogether.
    """
    import FreeCAD

    cut, cyl = _cut_box(doc)
    edge = _front_top(cut.Shape)[0]
    index = next(i for i, e in enumerate(cut.Shape.Edges, 1) if e.isSame(edge))
    native = doc.addObject("Part::Fillet", "Native")
    native.Base = cut
    native.Edges = [(index, 1.5, 1.5)]
    doc.recompute()
    assert _rounded_along_front_top(native.Shape, 1.5)

    cyl.Placement.Base = FreeCAD.Vector(10, 0, 0)
    doc.recompute()
    assert "Invalid" in native.State
    assert native.EdgeLinks[1][0].startswith("?")
    assert not any(e.isSame(cut.Shape.Edges[index - 1]) for e in _front_top(cut.Shape))


def test_an_impossible_radius_fails_loudly_and_keeps_the_reason(doc):
    from freecad.blend import advanced

    cut, _ = _cut_box(doc)
    blend = advanced.create(doc, cut, [(_front_top(cut.Shape)[0], 2.0)])
    blend.Radii = [30.0]
    doc.recompute()

    assert "Invalid" in blend.State
    assert "Refused before building" in blend.Diagnostics


def test_a_taper_is_parametric(doc):
    from freecad.blend import advanced

    cut, _ = _cut_box(doc)
    blend = advanced.create(doc, cut, [(_front_top(cut.Shape)[0], 1.0, 3.0)])
    assert blend.Shape.isValid()
    assert list(blend.EndRadii) == [3.0]
    assert blend.Shape.Volume < cut.Shape.Volume


def test_survives_a_plain_freecad_without_this_addon(doc, tmp_path, run_isolated):
    from freecad.blend import advanced

    cut, _ = _cut_box(doc)
    blend = advanced.create(doc, cut, [(_front_top(cut.Shape)[0], 2.0)])
    volume = blend.Shape.Volume
    path = tmp_path / "blend.FCStd"
    doc.saveAs(str(path))

    out = run_isolated(
        "import FreeCAD\n"
        "d = FreeCAD.openDocument(sys.argv[1])\n"
        "o = d.getObject('Blend')\n"
        "print('VOLUME', o.Shape.Volume, o.Shape.isValid())\n",
        path,
    )
    line = next(line for line in out.splitlines() if line.startswith("VOLUME"))
    _, saved, valid = line.split()
    assert float(saved) == pytest.approx(volume)
    assert valid == "True"


def test_a_radius_law_with_a_g2_section_is_parametric(doc):
    from freecad.blend import advanced
    from freecad.blend.geometry import G2, Law

    cut, _ = _cut_box(doc)
    edge = _front_top(cut.Shape)[0]
    blend = advanced.create(doc, cut, [(edge, Law([(0, 1), (0.5, 3), (1, 1)], G2))])

    assert "Invalid" not in blend.State, blend.Diagnostics
    assert blend.Section == "Smooth (G2)"
    assert blend.Laws == ["0:1, 0.5:3, 1:1"]
    assert blend.Strategy == "surface_built"
    first = blend.Shape.Volume

    blend.Laws = ["0:1, 0.5:2, 1:1"]
    doc.recompute()
    assert blend.Shape.Volume > first  # a smaller bulge removes less


def test_editing_keeps_an_edge_the_link_lost(doc):
    import FreeCAD

    from freecad.blend import advanced, panel

    cut, cyl = _cut_box(doc)
    blend = advanced.create(doc, cut, [(_front_top(cut.Shape)[0], 1.5)])
    cyl.Placement.Base = FreeCAD.Vector(10, 0, 0)  # splits that edge
    doc.recompute()
    assert blend.Edges[1][0].startswith("?")

    model = panel.model_for(blend)
    pieces = _front_top(cut.Shape)
    assert sorted(model.names()) == sorted(
        "Edge%d" % i for i, e in enumerate(cut.Shape.Edges, 1)
        if any(e.isSame(p) for p in pieces))
    assert all(row.radius == 1.5 for row in model.rows)

    model.write_to(blend)  # what OK does
    doc.recompute()
    assert not any(n.startswith("?") for n in blend.Edges[1])
    assert "Invalid" not in blend.State and _rounded_along_front_top(blend.Shape, 1.5)

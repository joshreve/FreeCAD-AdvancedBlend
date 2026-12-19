# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""The blend panel's model: rows, smooth runs, and reports worth reading."""
import pytest


def _part(doc, shape, name="Part"):
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = shape
    doc.recompute()
    return obj


def _rounded_slab():
    import Part

    slab = Part.makeBox(20, 20, 5)
    upright = [e for e in slab.Edges if abs(e.BoundBox.ZMax - e.BoundBox.ZMin - 5) < 1e-6]
    return slab.makeFillet(3.0, upright)


def test_tangent_chain_runs_round_a_rounded_rectangle():
    from freecad.blend import geometry

    slab = _rounded_slab()
    top = [e for e in slab.Edges
           if abs(e.BoundBox.ZMin - 5) < 1e-6 and abs(e.BoundBox.ZMax - 5) < 1e-6]
    chain = geometry.tangent_chain(slab, top[0])
    assert len(chain) == len(top) == 8


def test_tangent_chain_stops_at_corners():
    import Part

    from freecad.blend import geometry

    box = Part.makeBox(10, 10, 10)
    assert len(geometry.tangent_chain(box, box.Edges[0])) == 1


def test_whole_smooth_run_adds_the_rest_of_the_loop(doc):
    from freecad.blend import panel

    part = _part(doc, _rounded_slab())
    first = next(i for i, e in enumerate(part.Shape.Edges, 1)
                 if abs(e.BoundBox.ZMin - 5) < 1e-6 and abs(e.BoundBox.ZMax - 5) < 1e-6)
    model = panel.Model(part, ["Edge%d" % first], radius=1.0)
    added = model.add_chains()

    assert len(added) == 7 and len(model.rows) == 8
    assert all(row.radius == 1.0 for row in model.rows)


def test_report_names_the_edges_that_are_too_big_and_their_limit(doc):
    import Part

    from freecad.blend import isolation, panel

    part = _part(doc, Part.makeBox(10, 10, 10))
    model = panel.Model(part, ["Edge%d" % i for i in range(1, 13)], radius=6.0)
    report = model.check(isolation.NEVER)

    assert not report.ok
    assert report.offending()
    text = report.text()
    assert "Too big for: Edge1, Edge2, Edge3" in text
    assert "All 12 can take up to 5.000 mm (asked 6.000)." in text


def test_report_on_success_says_how(doc):
    import Part

    from freecad.blend import isolation, panel

    part = _part(doc, Part.makeBox(10, 10, 10))
    model = panel.Model(part, ["Edge1", "Edge2"], radius=1.0)
    model.rows[1].end = 2.0  # a taper
    report = model.check(isolation.NEVER)

    assert report.ok
    assert "Works" in report.text()
    assert model.specs()[1] == (model.rows[1].edge, 1.0, 2.0)


def test_limits_take_the_other_rows_into_account(doc):
    import Part

    from freecad.blend import panel

    part = _part(doc, Part.makeBox(10, 10, 10))
    alone = panel.Model(part, ["Edge1"]).limits()[0]
    together = panel.Model(part, ["Edge%d" % i for i in range(1, 13)]).limits()[0]
    assert alone == pytest.approx(10.0) and together == pytest.approx(5.0)


def test_a_law_row_and_a_g2_section_become_laws(doc):
    import Part

    from freecad.blend import geometry, isolation, panel

    part = _part(doc, Part.makeBox(20, 10, 10))
    model = panel.Model(part, ["Edge1"], radius=1.0)
    model.rows[0].law = [(0, 1.0), (0.5, 3.0), (1, 1.0)]
    model.section = geometry.G2
    spec = model.specs()[0]

    assert geometry.is_law(spec) and spec[1].section == geometry.G2
    report = model.check(isolation.NEVER)
    assert report.ok, report.text()
    assert "surface_built" in report.text()
    assert "Before that" not in report.text()  # only skipped strategies came first


def test_up_to_shows_what_built_where_the_room_is_there_but_occt_failed(doc):
    from freecad.blend import panel
    from freecad.blend.bridge import Suggestion

    box = doc.addObject("Part::Box", "Box")
    doc.recompute()
    model = panel.Model(box, ["Edge1"], radius=3.0)
    assert model.limits()[0] == pytest.approx(10.0)  # the room on a 10 mm box

    # As if OCCT had failed at 3 and the scaled fit had built 1.5 (D6).
    fit = Suggestion("R5", "scaled", shape=box.Shape, key="fit", edges=[0],
                     specs=[(model.rows[0].edge, 1.5)])
    report = panel.Report(None, [], model.names(), suggestions=[fit])
    assert model.learn(report)
    assert model.limits()[0] == pytest.approx(1.5)

    model.rows[0].radius = 1.0  # editing keeps what was learned
    assert model.limits()[0] == pytest.approx(1.5)

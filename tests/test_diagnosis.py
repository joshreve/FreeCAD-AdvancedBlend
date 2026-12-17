"""Diagnosis: fit radius and overflow class, measured on the corpus shapes."""
import pytest


def _diagnose(name):
    from corpus import cases
    from freecad.blend import diagnosis

    shape, specs, _ = cases.build(name)
    return diagnosis.diagnose(shape, specs, failed=True)


@pytest.mark.parametrize("name, kind", [
    ("box-all-edges-oversized", "D3"),
    ("rib-top", "D3"),
    ("plate-hole-near-edge", "D4"),
    ("slot-near-edge", "D4"),
    ("boss-near-edge", "D4"),
    ("pocket-floor-oversized", "D2"),
    ("wall-foot-oversized", "D2"),
    ("step-sliver", "D5"),
    ("step-0.2", "D5"),
    ("slot-floor-overlap", "D3"),
    ("rib-root", "D6"),
])
def test_each_overflow_case_gets_its_class(name, kind):
    found = {d.kind for d in _diagnose(name) if d.kind}
    assert kind in found, found


def test_the_fit_radius_is_the_room_on_the_face():
    from corpus import cases
    from freecad.blend import diagnosis

    shape, specs, _ = cases.build("slot-near-edge")
    assert diagnosis.fit_radius(shape, specs[0], specs) == pytest.approx(1.5, abs=1e-6)


def test_overlapping_blends_share_the_face():
    found = _diagnose("plate-front-overlap")
    assert all(d.fit == pytest.approx(1.0, abs=1e-6) for d in found)


def test_a_fitting_request_is_not_flagged():
    from corpus import cases
    from freecad.blend import diagnosis

    for name in ("box-all-edges-modest", "star-all-edges", "thin-plate-corners-past-thickness",
                 "shell-rim", "l-bracket-large"):
        shape, specs, _ = cases.build(name)
        assert all(d.fits_as_asked for d in diagnosis.diagnose(shape, specs)), name


def test_a_rim_on_a_disk_fits_up_to_the_disk_radius():
    found = _diagnose("cylinder-rim")  # a 5 mm cylinder, both rims
    rims = [d for d in found if d.edge.Curve.TypeId == "Part::GeomCircle"]
    assert [round(d.fit, 6) for d in rims] == [5.0, 5.0]


def test_a_boss_root_runs_off_the_plate():
    found = _diagnose("boss-root-oversized")  # r 4 boss on a 20 mm plate, at 6
    assert found[0].kind == "D2" and found[0].fit == pytest.approx(6.0)
    assert not found[0].fits_as_asked  # touching the side is not room enough


def test_a_hole_rim_near_the_edge_is_measured():
    found = _diagnose("plate-hole-near-edge")
    circle = next(d for d in found if d.edge.Curve.TypeId == "Part::GeomCircle")
    assert circle.measured and not circle.fits_as_asked


def test_other_curved_edges_are_not_measured():
    found = _diagnose("cone-frustum")
    assert not any(d.measured for d in found)


def test_the_panel_says_why(doc):
    from corpus import cases
    from freecad.blend import isolation, panel

    part = doc.addObject("Part::Feature", "Part")
    part.Shape = cases.build("slot-near-edge")[0]
    doc.recompute()
    edge = cases.FRONT_TOP(part.Shape)[0]
    name = "Edge%d" % next(i for i, e in enumerate(part.Shape.Edges, 1) if e.isSame(edge))
    model = panel.Model(part, [name], radius=2.5)
    assert model.limits()[0] == pytest.approx(1.5, abs=1e-6)
    assert "runs into a hole or boss in the face: fits up to 1.5" in "\n".join(
        model.diagnose())
    del isolation


def test_the_varying_law_is_judged_where_it_is_tight():
    from corpus import cases
    from freecad.blend import diagnosis
    from freecad.blend.geometry import Law

    shape, specs, _ = cases.build("slot-near-edge")
    edge = specs[0][0]
    small_in_the_middle = [(edge, Law([(0, 1.4), (1, 1.4)]))]
    assert diagnosis.diagnose(shape, small_in_the_middle)[0].fits_as_asked
    too_big = [(edge, Law([(0, 1), (0.5, 2), (1, 1)]))]
    assert not diagnosis.diagnose(shape, too_big)[0].fits_as_asked

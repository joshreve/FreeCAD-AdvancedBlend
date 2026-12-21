# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""The corpus itself: every case builds a sound input, and the oracle is honest."""


def test_every_case_builds_a_sound_input_with_edges():
    import Part  # noqa: F401

    from corpus import cases, oracle

    for name in cases.names():
        shape, specs, _ = cases.build(name)
        assert specs, "%s selects no edges" % name
        assert not oracle.faults(shape), "%s starts from a broken shape" % name


def test_case_names_are_unique():
    from corpus import cases

    assert len(set(cases.names())) == len(cases.names())


def test_oracle_sees_the_silently_invalid_fillet():
    import Part

    from corpus import oracle

    box = Part.makeBox(10, 10, 10)
    assert oracle.faults(box.makeFillet(6.0, box.Edges))
    assert not oracle.faults(box.makeFillet(2.0, box.Edges))


def test_oracle_sees_self_intersection_brepcheck_misses():
    """A 9 mm fillet through a 1 mm wall: isValid() passes, the BOP check does not."""
    from corpus import cases, oracle

    shape, specs, _ = cases.build("shell-outer-through-wall")
    result = shape.makeFillet(9.0, [edge for edge, _ in specs])
    assert result.isValid()
    assert any("BOP" in fault for fault in oracle.faults(result))


def test_per_edge_radii_follow_the_case():
    from corpus import cases

    _, specs, _ = cases.build("box-corner-three-radii")
    assert sorted(r for _, r in specs) == [1.0, 2.0, 3.0]


def test_stock_chamfers_are_scored_as_stock():
    """The chamfer baseline: a stock Part::Chamfer, judged like stock's fillet."""
    import pytest

    from corpus import cases, run, worker

    shape, specs, _ = cases.build("box-single-edge-small")
    result, detail = worker.stock(shape, specs, "Chamfer")
    assert detail is None and result.isValid()
    # One 1 mm chamfer along a 10 mm edge takes a half-square of 1 along it.
    assert shape.Volume - result.Volume == pytest.approx(10 * 0.5, rel=1e-9)
    assert run._outcome("stock-chamfer", {"detail": None, "faults": []}) == "valid"
    assert run._outcome("stock-chamfer", {"detail": None, "faults": ["x"]}) == "SILENTLY-INVALID"


def test_the_tools_checks_on_a_chamfer_are_read_as_such():
    from corpus import run

    assert run._checks_outcome({"detail": "not expressible"}) == "n/a"
    assert run._checks_outcome({"detail": None, "refused": True}) == "refused"
    assert run._checks_outcome({"detail": "failed", "refused": False}) == "no result"
    assert run._checks_outcome({"detail": None, "refused": False, "accepted": True}) == "accepted"
    assert run._checks_outcome({"detail": None, "refused": False, "accepted": False}) == "rejected"


def test_chamfer_labels_name_real_cases_and_fall_back_to_the_fillets():
    from corpus import cases

    names = set(cases.names())
    assert set(cases.CHAMFER_LABELS) <= names
    by_name = {case.name: case for case in cases.CASES}
    assert by_name["rib-root-meets-plate-edge"].labels(True) == ("", ())
    assert by_name["rib-root-meets-plate-edge"].labels()[0] == "D6"
    assert by_name["wall-foot-oversized"].labels(True)[1] == ("R2", "R4", "R5")
    assert by_name["hole-by-a-wall-foot"].labels(True) == by_name["hole-by-a-wall-foot"].labels()


def test_a_varying_request_becomes_a_varying_chamfer():
    import Part

    from corpus import worker
    from freecad.blend import geometry

    box = Part.makeBox(10, 10, 10)
    e = box.Edges[0]
    law = geometry.Law([(0, 1.0), (0.5, 2.0), (1, 1.0)])
    made = worker.chamfers_of([(e, 1.5), (e, 1.0, 2.0), (e, law)])
    assert [m[1].law is None for m in made] == [True, False, False]
    assert made[1][1].at(1.0) == (2.0, 2.0)
    assert made[2][1].law.points == law.points and made[2][1].equal

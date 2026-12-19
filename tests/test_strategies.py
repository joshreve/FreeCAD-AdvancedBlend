# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""The solver must never return an invalid solid, and must explain refusals."""


def test_solver_refuses_the_silently_invalid_case():
    import Part

    from freecad.blend import strategies

    box = Part.makeBox(10, 10, 10)
    result, attempts = strategies.solve(box, [(e, 6.0) for e in box.Edges])

    assert result is None
    assert attempts[0].name == "preflight"
    assert "Refused before building" in strategies.explain(attempts)


def test_solver_succeeds_on_a_reasonable_request():
    import Part

    from freecad.blend import strategies

    box = Part.makeBox(10, 10, 10)
    result, attempts = strategies.solve(box, [(e, 2.0) for e in box.Edges])

    assert result is not None
    assert result.isValid()
    assert len(result.Solids) == 1
    assert attempts[-1].ok


def test_solver_never_returns_an_invalid_shape():
    """Across the whole corpus: either a valid solid, or nothing."""
    import Part  # noqa: F401

    from corpus import cases
    from freecad.blend import strategies

    for name in cases.names():
        shape, specs, _ = cases.build(name)
        result, _attempts = strategies.solve(shape, specs)
        if result is not None:
            assert result.isValid(), "%s returned an invalid shape" % name
            assert len(result.Solids) == 1, "%s fragmented the part" % name


def test_explain_is_useful_when_everything_fails():
    import Part

    from freecad.blend import strategies

    box = Part.makeBox(10, 10, 10)

    def always_fails(shape, specs):
        raise RuntimeError("synthetic failure")

    result, attempts = strategies.solve(
        box, [(box.Edges[0], 1.0)], strategies=(always_fails,)
    )
    assert result is None
    text = strategies.explain(attempts)
    assert "always_fails" in text and "synthetic failure" in text


def test_mixed_radii_build_in_one_maker():
    """Chained makeFillet cannot do this: its edges belong to the original."""
    import Part

    from freecad.blend import strategies

    box = Part.makeBox(10, 10, 10)
    specs = [(e, 1.0 + i % 3) for i, e in enumerate(box.Edges)]
    result, attempts = strategies.solve(box, specs)

    assert result is not None, strategies.explain(attempts)
    assert attempts[-1].name == "all_at_once"


def test_a_taper_builds():
    import Part

    from freecad.blend import strategies

    box = Part.makeBox(10, 10, 10)
    result, attempts = strategies.solve(box, [(box.Edges[0], 1.0, 3.0)])
    assert result is not None, strategies.explain(attempts)


def test_sequential_passes_find_their_edges_again():
    """Largest first: each later pass must find what is left of its edge."""
    import Part

    from freecad.blend import geometry, strategies

    box = Part.makeBox(10, 10, 10)
    apart = []
    for edge in box.Edges:
        if not any(geometry.shares_vertex(edge, other) for other in apart):
            apart.append(edge)
    specs = list(zip(apart, [1.0, 2.0, 3.0], strict=False))
    assert len(specs) == 3
    result = strategies.largest_first(box, specs)

    assert result.isValid()
    radii = {round(e.Curve.Radius, 6) for e in result.Edges
             if e.Curve.TypeId == "Part::GeomCircle"}
    assert radii == {1.0, 2.0, 3.0}


def test_an_edge_swallowed_by_tangent_propagation_is_reported():
    """Round one corner edge and the other two join a smooth chain with it.

    OCCT then fillets the whole chain at the next radius, so the third edge is
    gone. The solver must say so, not quietly accept the wrong radius.
    """
    import Part
    import pytest

    from freecad.blend import strategies

    box = Part.makeBox(10, 10, 10)
    corner = [e for e in box.Edges
              if any(v.Point.distanceToPoint(Part.Vertex(10, 10, 10).Point) < 1e-7
                     for v in e.Vertexes)]
    with pytest.raises(strategies.EdgeLost):
        strategies.largest_first(box, list(zip(corner, [1.0, 2.0, 3.0], strict=True)))


def test_explain_gives_the_validators_reasons_not_no_result():
    import Part

    from freecad.blend import strategies

    box = Part.makeBox(10, 10, 10)

    def hands_back_garbage(shape, specs):
        return Part.makeBox(1, 1, 1)

    _, attempts = strategies.solve(
        box, [(box.Edges[0], 1.0)], strategies=(hands_back_garbage,))
    text = strategies.explain(attempts)
    assert "no result" not in text and "volume" in text

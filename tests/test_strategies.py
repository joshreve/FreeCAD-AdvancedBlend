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

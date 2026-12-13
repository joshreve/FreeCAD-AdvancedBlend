"""Validation must catch what OCCT's success flag does not."""


def test_oversized_fillet_is_rejected_even_though_occt_returned_it():
    """The case that justifies this project.

    Stock FreeCAD returns this shape and asks no questions.
    """
    import Part

    from freecad.blend import validate

    box = Part.makeBox(10, 10, 10)
    result = box.makeFillet(6.0, box.Edges)

    # OCCT raised nothing - it handed back a shape.
    assert result is not None
    # But it is not a valid solid, and we say so.
    assert not result.isValid()

    verdict = validate.validate(result, source=box)
    assert not verdict
    assert any("invalid" in r.lower() for r in verdict.reasons)


def test_good_fillet_passes():
    import Part

    from freecad.blend import validate

    box = Part.makeBox(10, 10, 10)
    verdict = validate.validate(box.makeFillet(2.0, box.Edges), source=box)

    assert verdict, verdict.reasons
    assert verdict.metrics["solids"] == 1
    assert verdict.metrics["volume_ratio"] < 1.0


def test_volume_growth_is_rejected():
    """A fillet removes material. Anything that adds it is wrong."""
    import Part

    from freecad.blend import validate

    small = Part.makeBox(5, 5, 5)
    bigger = Part.makeBox(10, 10, 10)

    verdict = validate.validate(bigger, source=small)
    assert not verdict
    assert any("added material" in r for r in verdict.reasons)


def test_null_and_missing_shapes_are_handled():
    from freecad.blend import validate

    assert not validate.validate(None)
    assert "nothing" in validate.validate(None).reasons[0]

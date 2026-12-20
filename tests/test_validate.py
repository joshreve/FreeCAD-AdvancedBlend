# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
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


def test_volume_far_outside_the_fillets_budget_is_rejected():
    """A result whose volume moved far more than these fillets could move it."""
    import Part

    from freecad.blend import validate

    small = Part.makeBox(5, 5, 5)
    bigger = Part.makeBox(10, 10, 10)

    verdict = validate.validate(bigger, source=small, specs=[(small.Edges[0], 0.5)])
    assert not verdict
    assert any("volume changed" in r for r in verdict.reasons)


def test_concave_fillet_adds_material_and_passes():
    """A fillet in an inside corner fills it in. That is not an error."""
    import Part

    import FreeCAD
    from freecad.blend import validate

    pocket = Part.makeBox(30, 30, 10).cut(
        Part.makeBox(10, 10, 5, FreeCAD.Vector(10, 10, 5)))
    floor = [e for e in pocket.Edges
             if abs(e.BoundBox.ZMin - 5) < 1e-6 and abs(e.BoundBox.ZMax - 5) < 1e-6]
    specs = [(e, 2.0) for e in floor]
    result = pocket.makeFillet(2.0, floor)

    assert result.Volume > pocket.Volume
    verdict = validate.validate(result, source=pocket, specs=specs)
    assert verdict, verdict.reasons


def test_tiny_radius_faces_are_not_called_degenerate():
    import Part

    from freecad.blend import validate

    box = Part.makeBox(10, 10, 10)
    specs = [(e, 1e-5) for e in box.Edges]
    verdict = validate.validate(box.makeFillet(1e-5, box.Edges), source=box, specs=specs)
    assert verdict, verdict.reasons


def test_null_and_missing_shapes_are_handled():
    from freecad.blend import validate

    assert not validate.validate(None)
    assert "nothing" in validate.validate(None).reasons[0]


def _long_chamfer():
    """A 1 mm chamfer along a 100 mm edge, made by OCCT: correct."""
    import Part

    bar = Part.makeBox(100, 10, 10)
    edge = next(e for e in bar.Edges if e.Length > 99 and abs(e.BoundBox.ZMin - 10) < 1e-6
                and abs(e.BoundBox.YMin) < 1e-6)
    return bar, edge, bar.makeChamfer(1.0, [edge])


def test_a_chamfer_is_sized_by_its_triangle():
    """It takes half a square of its distance along the edge: 50 mm3 here,
    more than twice what a fillet of 1 could, so a fillet's budget rejects it."""
    import pytest

    from freecad.blend import geometry, validate

    bar, edge, chamfered = _long_chamfer()
    assert bar.Volume - chamfered.Volume == pytest.approx(50.0, rel=1e-9)
    assert validate.validate(chamfered, source=bar, specs=[(edge, geometry.Chamfer(1.0))])
    verdict = validate.validate(chamfered, source=bar, specs=[(edge, 1.0)])
    assert not verdict and "fillets" in verdict.reasons[0]


def test_a_chamfer_far_past_its_triangle_is_rejected():
    from freecad.blend import geometry, validate

    bar, edge, _chamfered = _long_chamfer()
    deeper = bar.makeChamfer(3.0, [edge])     # 450 mm3 where 1 mm was asked
    verdict = validate.validate(deeper, source=bar, specs=[(edge, geometry.Chamfer(1.0))])
    assert not verdict and "chamfers" in verdict.reasons[0]

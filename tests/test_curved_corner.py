# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Curved edges at a corner: a D's arc, its flat and the seams between."""
import pytest


def _dprism():
    import FreeCAD
    import Part

    cyl = Part.makeCylinder(10, 10)
    box = Part.makeBox(20, 20, 10, FreeCAD.Vector(-10, 0, 0))
    return cyl.common(box).removeSplitter().Solids[0]


def _segment():
    """More than half a cylinder: its arcs run past 180 degrees, and its own
    seam splits each into two halves running on into each other."""
    import FreeCAD
    import Part

    cyl = Part.makeCylinder(10, 10)
    box = Part.makeBox(20, 20, 10, FreeCAD.Vector(-10, -5, 0))
    return cyl.common(box).removeSplitter().Solids[0]


def _notch():
    import FreeCAD
    import Part

    box = Part.makeBox(30, 20, 10)
    return box.cut(Part.makeCylinder(5, 10, FreeCAD.Vector(15, 0, 0))).Solids[0]


def _pocket():
    """A D-shaped pocket: its floor's arc and flat, and the seams up from it."""
    import FreeCAD
    import Part

    block = Part.makeBox(40, 40, 15)
    return block.cut(_dprism().translate(FreeCAD.Vector(20, 15, 5))).Solids[0]


def _real(shape):
    """Every edge between two faces (not a cylinder's own seam)."""
    import Part

    return [e for e in shape.Edges
            if len({f.hashCode() for f in shape.ancestorsOfType(e, Part.Face)}) == 2]


def _clean(shape):
    shape.check(True)  # raises on any BOP fault
    return shape.isValid() and len(shape.Solids) == 1


def _seams(shape):
    from freecad.blend import surface

    return [e for e in shape.Edges if surface.along(shape, e)]


@pytest.mark.parametrize("make", [_dprism, _notch])
@pytest.mark.parametrize("radius", [1.0, 2.0])
def test_a_seam_along_a_cylinder_is_exact(make, radius):
    from freecad.blend import surface

    shape = make()
    seams = _seams(shape)
    assert len(seams) == 2
    for edge in seams:
        result = surface.blend_edge(shape, edge, surface._law((edge, radius)))
        assert _clean(result)
        assert result.Volume == pytest.approx(shape.makeFillet(radius, [edge]).Volume,
                                              rel=1e-9)


def test_a_law_on_a_seam_is_out_of_scope():
    from freecad.blend import surface
    from freecad.blend.geometry import Law

    shape = _dprism()
    reason = surface.applicable(shape, [(_seams(shape)[0], Law([(0, 1), (1, 2)]))])
    assert reason and "curves across it" in reason


@pytest.mark.parametrize("radius", [1.0, 2.0])
def test_every_edge_of_a_d(radius):
    from freecad.blend import corner, surface

    shape = _dprism()
    result = surface.surface_built(shape, [(e, radius) for e in shape.Edges])
    assert _clean(result)
    assert max(e.Tolerance for e in result.Edges) <= corner.MAX_TOLERANCE
    assert result.Volume == pytest.approx(shape.makeFillet(radius, shape.Edges).Volume,
                                          rel=3e-4)


@pytest.mark.parametrize("make", [_segment, _notch, _pocket])
def test_curved_corners(make):
    import FreeCAD

    from freecad.blend import surface

    shape = make()
    edges = _real(shape)
    if make is _notch:  # the notch and the front edges beside it
        corners = [FreeCAD.Vector(x, 0, z) for x in (10, 20) for z in (0, 10)]
        edges = [e for e in edges
                 if any(v.Point.distanceToPoint(p) < 1e-6 for v in e.Vertexes for p in corners)]
    if make is _pocket:  # the floor's arc and flat, and the seams
        edges = [e for e in edges if e.BoundBox.XMin > 9 and e.BoundBox.XMax < 31
                 and e.BoundBox.YMin > 14 and e.BoundBox.ZMin > 4.9
                 and (e.BoundBox.ZMax < 5.1 or e.BoundBox.ZLength > 1)]
    result = surface.surface_built(shape, [(e, 1.0) for e in edges])
    assert _clean(result)
    assert result.Volume == pytest.approx(shape.makeFillet(1.0, edges).Volume, rel=1e-5)


def _round(edge):
    return edge.Curve.TypeId == "Part::GeomCircle"


@pytest.mark.parametrize("size", [
    lambda e: 2.0 if _round(e) else (1.5 if e.BoundBox.ZLength > 1 else 1.0),
    "bulge", "ramp", "g2"], ids=["uneven", "bulge", "ramp", "g2"])
def test_a_d_beyond_stock(size):
    from freecad.blend import corner, surface
    from freecad.blend.geometry import G2, Law

    shape = _dprism()
    laws = {"bulge": Law([(0, 1), (0.5, 2), (1, 1)]), "ramp": Law([(0, 1), (1, 2)])}
    specs = []
    for e in shape.Edges:
        if size in laws:
            specs.append((e, laws[size] if _round(e) else 1.0))
        elif size == "g2":  # G2 round the top and bottom, the seams round
            specs.append((e, Law([(0, 1), (1, 1)], section=G2) if e.BoundBox.ZLength < 1e-6
                          else 1.0))
        else:
            specs.append((e, size(e)))
    result = surface.surface_built(shape, specs)
    assert _clean(result)
    assert max(e.Tolerance for e in result.Edges) <= corner.MAX_TOLERANCE

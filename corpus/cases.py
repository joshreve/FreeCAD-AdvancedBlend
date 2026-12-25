# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Blend cases, including ones stock FreeCAD gets wrong.

Each case is a :class:`Case`: a shape builder, an edge selector and a radius
(one number for every edge, or a function giving each edge its own). The
``source`` says where it came from: an upstream report, or a failure observed
directly on the installed build while building this corpus.

What stock does with each case is not written here. ``corpus/run.py`` measures
it, every run, so the notes cannot go stale.
"""
import dataclasses
import math
import os
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    name: str
    build: Callable
    select: Callable
    radius: float | Callable
    note: str
    source: str = "observed"
    #: For a request that does not fit as asked: why not (D1-D6, see the
    #: bridge plan), and the treatments that would be a right answer. "R1"-"R3"
    #: build the blend exactly; "R4"-"R6" are approximations offered as
    #: suggestions; "refuse" means saying no, with the reason, is right.
    overflow: str = ""
    accepts: tuple = ()
    #: The same for the request as chamfers, where it differs: a chamfer meets
    #: each face its distance away, where a fillet meets it r cot(a/2) away,
    #: so one may fit where the other does not. ``None``: the fillet's. R4 for
    #: a chamfer is the flat across the narrow face (or a ridge).
    chamfer_overflow: str | None = None
    chamfer_accepts: tuple | None = None

    def labels(self, chamfer=False):
        """``(overflow, accepts)`` for the request as fillets, or as chamfers."""
        if chamfer and self.chamfer_overflow is not None:
            return self.chamfer_overflow, self.chamfer_accepts or ()
        return self.overflow, self.accepts


# --- Shapes ------------------------------------------------------------------

_UPSTREAM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "upstream")


def _brep(name):
    """An upstream report's own model, from ``corpus/upstream``."""
    def build():
        import Part
        shape = Part.Shape()
        shape.importBrep(os.path.join(_UPSTREAM, name + ".brep"))
        return shape
    return build


def _edges(*numbers):
    """Edges by number, as the report's Draw script explodes them (1-based)."""
    def select(shape):
        return [shape.Edges[n - 1] for n in numbers]
    return select

def _v(x, y, z):
    import FreeCAD
    return FreeCAD.Vector(x, y, z)


def _box(length=10.0, width=10.0, height=10.0):
    def build():
        import Part
        return Part.makeBox(length, width, height)
    return build


def _d_prism(radius=10.0, height=10.0):
    """Half a cylinder: at each corner an arc, the flat's edge and the seam
    down the cylinder meet."""
    def build():
        import FreeCAD
        import Part
        cylinder = Part.makeCylinder(radius, height)
        box = Part.makeBox(2 * radius, radius, height, FreeCAD.Vector(-radius, 0, 0))
        return cylinder.common(box).removeSplitter().Solids[0]
    return build


def _cylinder(radius=5.0, height=20.0):
    def build():
        import Part
        return Part.makeCylinder(radius, height)
    return build


def _cone(r1, r2, height):
    def build():
        import Part
        return Part.makeCone(r1, r2, height)
    return build


def _l_bracket(split=True):
    def build():
        import Part
        shape = Part.makeBox(40, 10, 25).fuse(Part.makeBox(10, 40, 25))
        return shape.removeSplitter() if split else shape
    return build


def _coplanar_boxes():
    import Part
    return Part.makeBox(10, 10, 10).fuse(Part.makeBox(10, 10, 10, _v(10, 0, 0)))


def _shelled(thickness, size=20.0):
    """An open-topped box, the shape of upstream #1808."""
    def build():
        import Part
        box = Part.makeBox(size, size, size)
        top = [f for f in box.Faces if abs(f.CenterOfMass.z - size) < 1e-6]
        return box.makeThickness(top, thickness, 1e-3)
    return build


def _plate_with_hole(x):
    def build():
        import Part
        return Part.makeBox(20, 20, 10).cut(Part.makeCylinder(3, 10, _v(x, 10, 0)))
    return build


def _boss():
    import Part
    return Part.makeBox(20, 20, 5).fuse(
        Part.makeCylinder(4, 10, _v(10, 10, 5))).removeSplitter()


def _pocket():
    import Part
    return Part.makeBox(30, 30, 10).cut(Part.makeBox(10, 10, 5, _v(10, 10, 5)))


def _blind_hole(x, depth):
    import Part
    return Part.makeBox(20, 20, 10).cut(Part.makeCylinder(3, depth, _v(x, 10, 10 - depth)))


def _slot_near_edge():
    import Part
    return Part.makeBox(30, 20, 10).cut(Part.makeBox(10, 3, 10, _v(10, 1.5, 0)))


def _boss_near_edge():
    import Part
    return Part.makeBox(30, 20, 5).fuse(
        Part.makeCylinder(1, 3, _v(15, 2.5, 5))).removeSplitter()


def _hole_near_corner():
    import Part
    return Part.makeBox(20, 20, 10).cut(Part.makeCylinder(2, 10, _v(3.5, 3.5, 0)))


def _step(height):
    def build():
        import Part
        return Part.makeBox(20, 10, 10).fuse(
            Part.makeBox(10, 10, 10 + height, _v(10, 0, 0))).removeSplitter()
    return build


def _wall_on_plate(width=2.0, height=3.0):
    def build():
        import Part
        return Part.makeBox(30, 30, 3).fuse(
            Part.makeBox(width, 30, height, _v(14, 0, 3))).removeSplitter()
    return build


def _slot(width=2.0, depth=5.0):
    def build():
        import Part
        return Part.makeBox(30, 20, 10).cut(
            Part.makeBox(width, 20, depth, _v(15 - width / 2, 0, 10 - depth)))
    return build


def _filleted_box():
    import Part
    box = Part.makeBox(10, 10, 10)
    return box.makeFillet(3.0, [box.Edges[0]])


def _chamfered_box():
    import Part
    box = Part.makeBox(10, 10, 10)
    return box.makeChamfer(2.0, [box.Edges[0]])


def _sphere_pocket():
    import Part
    return Part.makeBox(10, 10, 10).cut(Part.makeSphere(4, _v(10, 10, 10)))


def _stepped():
    """Two boxes whose tops differ by 0.05 mm: a sliver of a step."""
    import Part
    return Part.makeBox(20, 10, 10).fuse(
        Part.makeBox(10, 10, 10.05, _v(10, 0, 0))).removeSplitter()


def _star():
    import Part
    points = [
        _v((8 if i % 2 == 0 else 3) * math.cos(i * math.pi / 5),
           (8 if i % 2 == 0 else 3) * math.sin(i * math.pi / 5), 0)
        for i in range(10)
    ]
    return Part.Face(Part.makePolygon(points + [points[0]])).extrude(_v(0, 0, 5))


def _spline_slab():
    import Part
    curve = Part.BSplineCurve()
    curve.interpolate([_v(0, 0, 0), _v(10, 5, 0), _v(20, -5, 0), _v(30, 0, 0),
                       _v(30, 10, 0), _v(0, 10, 0), _v(0, 0, 0)])
    return Part.Face(Part.Wire(curve.toShape())).extrude(_v(0, 0, 5))


def _smooth_outline():
    """A slab on a periodic spline: a curved outline with no corner."""
    import Part
    curve = Part.BSplineCurve()
    curve.interpolate([_v(0, 0, 0), _v(20, -3, 0), _v(30, 8, 0), _v(10, 15, 0),
                       _v(-5, 8, 0)], PeriodicFlag=True)
    return Part.Face(Part.Wire(curve.toShape())).extrude(_v(0, 0, 5))


def _wavy_wall():
    """A block with one wavy side: an open spline edge, its end walls 46 and
    41 degrees off square."""
    import Part
    curve = Part.BSplineCurve()
    curve.interpolate([_v(0, 0, 0), _v(10, 3, 0), _v(20, -2, 0), _v(30, 0, 0)])
    outline = Part.Wire([curve.toShape(), Part.LineSegment(_v(30, 0, 0), _v(30, 20, 0)).toShape(),
                         Part.LineSegment(_v(30, 20, 0), _v(0, 20, 0)).toShape(),
                         Part.LineSegment(_v(0, 20, 0), _v(0, 0, 0)).toShape()])
    return Part.Face(outline).extrude(_v(0, 0, 8))


def _wavy_foot_into_bosses():
    """The wavy wall with a boss at each end, standing on a plate: its spline
    foot ends on the bosses' cylinders."""
    import Part
    shape = _wavy_wall().fuse([Part.makeCylinder(4, 12, _v(0, 2, 0)),
                               Part.makeCylinder(4, 12, _v(30, 2, 0))])
    return shape.fuse(Part.makeBox(60, 50, 3, _v(-15, -20, -3))).removeSplitter()


def _leaning_block():
    """A block whose end walls lean out, 5 mm over its 20 mm depth."""
    import Part
    return Part.Face(Part.makePolygon([_v(0, 0, 0), _v(30, 0, 0), _v(35, 20, 0),
                                       _v(-5, 20, 0), _v(0, 0, 0)])).extrude(_v(0, 0, 8))


def _rib_into_boss():
    """A rib on a plate running into a boss taller than it."""
    import Part
    return Part.makeBox(40, 40, 3).fuse([Part.makeBox(16, 2, 8, _v(0, 19, 3)),
                                         Part.makeCylinder(6, 15, _v(20, 20, 3))]).removeSplitter()


def _block_into_boss():
    """A block with a boss at one end: its front top edge runs into it."""
    import Part
    return Part.makeBox(30, 20, 8).fuse(Part.makeCylinder(4, 12, _v(30, 3, 0))).removeSplitter()


def _hole_through_edge():
    """A 20 mm block with a 2 mm hole down through its front top edge."""
    import Part
    return Part.makeBox(20, 20, 20).cut(Part.makeCylinder(1, 20, _v(10, 0, 0)))


def _hole_through_foot():
    """A wall on a plate with a 2 mm hole down through the wall's foot."""
    import Part
    part = Part.makeBox(30, 30, 3).fuse(Part.makeBox(30, 5, 15, _v(0, 10, 3))).removeSplitter()
    return part.cut(Part.makeCylinder(1, 20, _v(15, 10, -1)))


def _hole_by_foot():
    """A wall on a plate with a 1.2 mm hole in the plate 1 mm before it."""
    import Part
    part = Part.makeBox(30, 30, 3).fuse(Part.makeBox(30, 5, 15, _v(0, 10, 3))).removeSplitter()
    return part.cut(Part.makeCylinder(0.6, 10, _v(15, 9, -1)))


def _hole_by_boss():
    """A boss on a plate with a 1 mm hole 0.3 mm from its foot."""
    import Part
    part = Part.makeBox(30, 30, 3).fuse(Part.makeCylinder(5, 10, _v(15, 15, 3))).removeSplitter()
    return part.cut(Part.makeCylinder(0.5, 10, _v(15, 9.2, -1)))


def _rounded_upright():
    """A block with its x=20 front upright rounded at 3."""
    import Part
    box = Part.makeBox(20, 10, 8)
    return box.makeFillet(3.0, [e for e in box.Edges if e.BoundBox.XMin > 20 - 1e-6
                                and e.BoundBox.YMax < 1e-6])


def _tangent_boss():
    """A block with a taller round boss at its x=20 end, its front face
    tangent to the boss."""
    import Part
    shape = Part.makeBox(20, 10, 8).fuse(Part.makeCylinder(5, 14, _v(20, 5, 0)))
    return shape.removeSplitter()


def _three_walled_point(x=22):
    """A block whose x=20 end comes to a three-faced point at its top front
    corner (``x`` below 20: a three-faced dent)."""
    import Part
    a, b, c, d = _v(0, 0, 0), _v(20, 0, 0), _v(20, 10, 0), _v(0, 10, 0)
    up = _v(0, 0, 8)
    A, B, C, D = a + up, b + up, c + up, d + up
    Q, P = _v(x, 1, 4), _v(x, 5, 6)
    polygons = [[a, d, c, b], [A, B, C, D], [a, b, B, A], [c, d, D, C], [d, a, A, D],
                [b, B, Q], [B, P, Q], [B, C, P], [C, c, P], [P, c, Q], [Q, c, b]]
    shape = Part.Solid(Part.Shell([Part.Face(Part.makePolygon(x + [x[0]])) for x in polygons]))
    if shape.Volume < 0:
        shape.reverse()
    return shape


def _three_walled_dent_foot():
    """The three-faced dent turned over and stood on a plate: its front foot
    edge ends in the dent, concave."""
    import Part
    shape = _three_walled_point(18).mirror(_v(0, 0, 4), _v(0, 0, 1))
    return shape.fuse(Part.makeBox(50, 40, 3, _v(-15, -20, -3))).removeSplitter()


def _along(y, z):
    def select(shape):
        return [e for e in _flat_at(z)(shape)
                if abs(e.BoundBox.YMin - y) < 1e-6 and abs(e.BoundBox.YMax - y) < 1e-6]
    return select


def _rounded_slab():
    import Part
    box = Part.makeBox(20, 20, 5)
    return box.makeFillet(3.0, VERTICAL_EDGES(box))


def _ribbed_plate():
    import Part
    return Part.makeBox(30, 30, 3).fuse(
        Part.makeBox(1, 30, 10, _v(14.5, 0, 3))).removeSplitter()


def _tapered_rib():
    """The ribbed plate's rib with draft: 2 mm at its root, 1 mm at its top."""
    import Part
    section = Part.makePolygon([_v(14, 0, 3), _v(16, 0, 3), _v(15.5, 0, 10),
                                _v(14.5, 0, 10), _v(14, 0, 3)])
    rib = Part.Face(section).extrude(_v(0, 30, 0))
    return Part.makeBox(30, 30, 3).fuse(rib).removeSplitter()


def _pipe_cross():
    import Part
    a = Part.makeCylinder(5, 30, _v(-15, 0, 0), _v(1, 0, 0))
    b = Part.makeCylinder(5, 30, _v(0, -15, 0), _v(0, 1, 0))
    return a.fuse(b).removeSplitter()


def _pipe_tee(branch):
    def build():
        import Part
        a = Part.makeCylinder(5, 30, _v(-15, 0, 0), _v(1, 0, 0))
        b = Part.makeCylinder(branch, 15, _v(0, 0, 0), _v(0, 1, 0))
        return a.fuse(b).removeSplitter()
    return build


def _boss_on_drum():
    import Part
    a = Part.makeCylinder(10, 20)
    b = Part.makeCylinder(2, 15, _v(0, 0, 10), _v(1, 0, 0))
    return a.fuse(b).removeSplitter()


def _sewn_half_cylinders(shift):
    """Upstream #1769: two prisms of a half-disc, sewn, the upper one tilted."""
    def build():
        import Part
        arc = Part.ArcOfCircle(
            Part.Circle(_v(0, 0, 0), _v(0, 0, 1), 500), 0, math.pi).toShape()
        chord = Part.LineSegment(_v(-500, 0, 0), _v(500, 0, 0)).toShape()
        base = Part.Face(Part.Wire([arc, chord]))
        upper = base.extrude(_v(shift, 100, 200))
        lower = base.extrude(_v(0, 0, -300))

        def off_base(face):
            return abs(face.CenterOfMass.z) > 1e-6 or face.Area < 1

        shell = Part.Shell(
            [f for f in upper.Faces if off_base(f)]
            + [f for f in lower.Faces if off_base(f)])
        shell.sewShape()
        return Part.Solid(shell)
    return build


# --- Edge selectors ----------------------------------------------------------

def ALL_EDGES(shape):
    return list(shape.Edges)


def FIRST_EDGE(shape):
    return [shape.Edges[0]]


def VERTICAL_EDGES(shape):
    """Edges running straight up, through the thickness."""
    return [
        e for e in shape.Edges
        if abs(e.Vertexes[0].Point.x - e.Vertexes[-1].Point.x) < 1e-7
        and abs(e.Vertexes[0].Point.y - e.Vertexes[-1].Point.y) < 1e-7
        and e.Length > 1e-7
    ]


def _flat_at(z):
    def select(shape):
        return [e for e in shape.Edges
                if abs(e.BoundBox.ZMin - z) < 1e-6 and abs(e.BoundBox.ZMax - z) < 1e-6]
    return select


def TOP_EDGES(shape):
    return _flat_at(shape.BoundBox.ZMax)(shape)


def _curve_type(edge):
    return edge.Curve.TypeId


def STRAIGHT_TOP_EDGES(shape):
    return [e for e in TOP_EDGES(shape) if _curve_type(e) != "Part::GeomCircle"]


def CIRCLES_AT(z):
    def select(shape):
        return [e for e in _flat_at(z)(shape) if _curve_type(e) == "Part::GeomCircle"]
    return select


def INTERSECTION_EDGES(shape):
    """Where two curved bodies meet: neither line nor circle."""
    return [e for e in shape.Edges
            if _curve_type(e) not in ("Part::GeomCircle", "Part::GeomLine")]


def LINES(shape):
    return [e for e in shape.Edges if _curve_type(e) == "Part::GeomLine"]


def CORNER_EDGES(shape):
    """The three edges meeting at the box's far corner."""
    corner = shape.BoundBox
    point = (corner.XMax, corner.YMax, corner.ZMax)
    return [
        e for e in shape.Edges
        if any(abs(v.Point.x - point[0]) + abs(v.Point.y - point[1])
               + abs(v.Point.z - point[2]) < 1e-7 for v in e.Vertexes)
    ]


def SHELL_OUTER_EDGES(shape):
    """Every outside edge of an open box except the rim."""
    box = shape.BoundBox
    return [
        e for e in shape.Edges
        if e.BoundBox.ZMax < box.ZMax - 1e-6 and (
            abs(e.BoundBox.XMin - box.XMin) < 1e-6
            or abs(e.BoundBox.XMax - box.XMax) < 1e-6
            or abs(e.BoundBox.YMin - box.YMin) < 1e-6
            or abs(e.BoundBox.YMax - box.YMax) < 1e-6
            or abs(e.BoundBox.ZMin - box.ZMin) < 1e-6)
    ]


def SHELL_INNER_EDGES(shape):
    """The inside edges of an open box, below the rim."""
    box = shape.BoundBox
    return [
        e for e in shape.Edges
        if e.BoundBox.ZMax < box.ZMax - 1e-6
        and e.BoundBox.ZMin > box.ZMin + 1e-6
        and e.BoundBox.XMin > box.XMin + 1e-6 and e.BoundBox.XMax < box.XMax - 1e-6
        and e.BoundBox.YMin > box.YMin + 1e-6 and e.BoundBox.YMax < box.YMax - 1e-6
    ] + [
        e for e in shape.Edges
        if abs(e.BoundBox.ZMin - e.BoundBox.ZMax) > 1e-6
        and e.BoundBox.XMin > box.XMin + 1e-6 and e.BoundBox.XMax < box.XMax - 1e-6
        and e.BoundBox.YMin > box.YMin + 1e-6 and e.BoundBox.YMax < box.YMax - 1e-6
    ]


def WALL_FOOT(shape):
    """The concave edges where an upright wall meets its plate (z=3)."""
    return [e for e in _flat_at(3)(shape)
            if 13 < e.BoundBox.XMin < 17 and abs(e.BoundBox.XMin - e.BoundBox.XMax) < 1e-6]


def FRONT_TOP(shape):
    """The straight edge along the top of the front face (y=0)."""
    front = [f for f in shape.Faces if abs(f.BoundBox.YMax) < 1e-6]
    top = max(front, key=lambda f: f.BoundBox.ZMax).BoundBox.ZMax
    return [e for e in _flat_at(top)(shape)
            if abs(e.BoundBox.YMax) < 1e-6 and _curve_type(e) == "Part::GeomLine"]


def FRONT_LONG_EDGES(shape):
    """Both long edges of the front face of a plate (top and bottom)."""
    box = shape.BoundBox
    return [e for e in LINES(shape)
            if abs(e.BoundBox.YMax - box.YMin) < 1e-6
            and e.BoundBox.XLength > box.XLength - 1e-6]


def SLOT_FLOOR(shape):
    """The two concave edges along the bottom of a slot."""
    box = shape.BoundBox
    return [e for e in _flat_at(5)(shape)
            if e.BoundBox.YLength > box.YLength - 1e-6 and 13 < e.BoundBox.XMin < 17]


def TWO_TOP_EDGES_AT_ORIGIN(shape):
    """The top edges along x=0 and y=0, meeting at the origin corner."""
    return [e for e in TOP_EDGES(shape) if _curve_type(e) == "Part::GeomLine"
            and (abs(e.BoundBox.XMax) < 1e-6 or abs(e.BoundBox.YMax) < 1e-6)]


def RIB_ROOT(shape):
    """The two concave edges where the rib's sides meet the plate."""
    return [e for e in _flat_at(3)(shape) if 14 < e.BoundBox.XMin < 16
            and e.BoundBox.XLength < 1e-6]


def RIB_ROOT_AND_PLATE(shape):
    """The root edges, and the plate's two top edges that start where the rib
    ends flush with the plate: concave meeting convex at a vertex."""
    return [e for e in _flat_at(3)(shape) if 14 < e.BoundBox.XMin < 16]


def SEWN_SEAM(shape):
    return [e for e in shape.Edges
            if _curve_type(e) == "Part::GeomCircle" and abs(e.BoundBox.ZMax) < 1e-3]


# --- Radius functions, for cases that give each edge its own ------------------

def _cycling(*radii):
    def radius(index, _edge):
        return radii[index % len(radii)]
    return radius


def _growing(start, step):
    def radius(index, _edge):
        return start + step * index
    return radius


def _law(points, section="circular"):
    """A radius law for every edge of a case: beyond what Part::Fillet expresses."""
    def radius(_index, _edge):
        from freecad.blend.geometry import Law
        return Law(points, section)
    return radius


def _law_on_arcs(points, other=1.0):
    """A law on the round edges, ``other`` on the straight ones."""
    def radius(_index, edge):
        from freecad.blend.geometry import Law
        if edge.Curve.TypeId == "Part::GeomCircle":
            return Law(points)
        return other
    return radius


def _g2_cycling(*radii):
    """A constant G2 section, its size cycling through ``radii`` edge by edge."""
    def radius(index, _edge):
        from freecad.blend.geometry import G2, Law
        return Law([(0, radii[index % len(radii)])], G2)
    return radius


def FRONT_LEFT_UPRIGHT(shape):
    """The upright edge at the box's origin corner."""
    return [e for e in VERTICAL_EDGES(shape)
            if abs(e.BoundBox.XMin) < 1e-6 and abs(e.BoundBox.YMin) < 1e-6]


def L_INSIDE_UPRIGHT(shape):
    """The concave upright edge in the crook of the L."""
    return [e for e in VERTICAL_EDGES(shape)
            if abs(e.BoundBox.XMin - 10) < 1e-6 and abs(e.BoundBox.YMin - 10) < 1e-6]


# --- Across several flats ----------------------------------------------------
# Faceted parts: a polygon outline extruded, an arch of flats, a chamfer, a
# roof or a floor of several. A fillet there crosses, or meets, flats that are
# not square to it, so the room each face gives is not its width.

def _prism(points, length=30.0):
    """An outline in XZ, extruded 30 along Y."""
    import Part
    corners = [_v(x, 0, z) for x, z in points]
    return Part.Face(Part.makePolygon(corners + corners[:1])).extrude(_v(0, length, 0))


def _faceted_arch(flats=8):
    """A wall 8 wide on a plate, topped with a half-round of ``flats`` flats."""
    def build():
        import math

        import Part
        top = [(15 - 4 * math.cos(math.pi * i / flats), 7 + 4 * math.sin(math.pi * i / flats))
               for i in range(flats + 1)]
        wall = _prism([(11, 3)] + top + [(19, 3)])
        return Part.makeBox(30, 30, 3).fuse(wall).removeSplitter()
    return build


def ARCH_CREASES(shape):
    """The creases between the arch's flats."""
    return [e for e in _running_along_y(shape) if e.BoundBox.ZMin > 7.01
            and 11.01 < e.BoundBox.XMin < 18.99]


def ARCH_TOP_CREASE(shape):
    """One crease, the one left of the arch's crown."""
    return [sorted(ARCH_CREASES(shape), key=lambda e: e.BoundBox.XMin)[2]]


def _running_along_y(shape):
    """Straight edges 30 long along Y: the creases of a ``_prism``."""
    return [e for e in shape.Edges if abs(e.BoundBox.YMax - e.BoundBox.YMin - 30) < 1e-6
            and abs(e.BoundBox.XMax - e.BoundBox.XMin) < 1e-6
            and abs(e.BoundBox.ZMax - e.BoundBox.ZMin) < 1e-6]


def _at_xz(x, z):
    def select(shape):
        return [e for e in _running_along_y(shape)
                if abs(e.BoundBox.XMin - x) < 1e-6 and abs(e.BoundBox.ZMin - z) < 1e-6]
    return select


def _chamfered_block():
    """A 20 x 30 x 10 block with a 1 mm chamfer along one top edge."""
    import Part
    block = Part.makeBox(20, 30, 10)
    return block.makeChamfer(1.0, _at_xz(20, 10)(block))


def _roof():
    """A block whose top falls to one side over four shallow flats."""
    return _prism([(0, 0), (20, 0), (20, 10), (18.5, 10.4), (17, 10.7), (15.5, 10.9),
                   (14, 11), (0, 11)])


def _stair_foot():
    """A wall standing on a floor of 1 mm treads, each 0.3 below the last."""
    outline = [(0, 0), (30, 0)]
    for k in range(12, -1, -1):
        outline += [(18 + k, 6.6 - 0.3 * k), (17 + k, 6.6 - 0.3 * k)]
    return _prism(outline + [(17, 10), (15, 10), (15, 3), (0, 3)])


def _faceted_cylinder(sides, radius=8.0, height=6.0):
    """A cylinder of ``sides`` flats, the way a polygon sketch pads."""
    def build():
        import math

        import Part
        corners = [_v(15 + radius * math.cos(2 * math.pi * i / sides),
                      15 + radius * math.sin(2 * math.pi * i / sides), 0)
                   for i in range(sides)]
        return Part.Face(Part.makePolygon(corners + corners[:1])).extrude(_v(0, 0, height))
    return build


# --- The corpus --------------------------------------------------------------

CASES = [
    # Boxes
    Case("box-single-edge-small", _box(), FIRST_EDGE, 1.0, "Baseline. Must always pass."),
    Case("box-all-edges-modest", _box(), ALL_EDGES, 2.0, "All 12 edges, comfortable radius."),
    Case("box-all-edges-oversized", _box(), ALL_EDGES, 6.0,
         "Radius over half the box. Returns isValid()==False with no error; the "
         "class that crashes upstream.", "OCCT #1808, #1822",
         overflow="D3", accepts=('R5', 'refuse')),
    Case("box-all-edges-at-limit", _box(), ALL_EDGES, 4.999,
         "Just under half the box: the fillets almost meet."),
    Case("box-all-edges-equal-adjacent", _box(), ALL_EDGES, 3.0,
         "Every adjacent pair shares a radius.", "OCCT #1701"),
    Case("box-corner-three-radii", _box(), CORNER_EDGES, _cycling(1.0, 2.0, 3.0),
         "Three different radii meeting at one corner."),
    Case("box-all-edges-mixed-radii", _box(), ALL_EDGES, _cycling(1.0, 2.0, 3.0),
         "Per-edge radii across a whole box."),
    Case("box-tiny-radius", _box(), ALL_EDGES, 1e-5, "Radius near the modelling tolerance."),
    Case("filleted-box-all-edges", lambda: _filleted_box(), ALL_EDGES, 3.0,
         "Fillet again over an existing fillet of the same radius."),
    Case("chamfered-box-all-edges", lambda: _chamfered_box(), ALL_EDGES, 1.0,
         "Fillet a part that already has a chamfer."),

    # Thin plates and walls
    Case("thin-plate-edges", _box(50, 50, 1.5), VERTICAL_EDGES, 0.6,
         "Thin wall, corner edges through the thickness."),
    Case("thin-plate-corners-past-thickness", _box(50, 50, 1.5), VERTICAL_EDGES, 2.0,
         "Radius past the plate thickness. Legitimate: the corner fillet grows into "
         "the 50 mm plan directions, not the thickness."),
    Case("rib-root", lambda: _ribbed_plate(), RIB_ROOT, 2.0,
         "Concave fillets at the foot of a 1 mm rib, both sides."),
    Case("rib-root-meets-plate-edge", lambda: _ribbed_plate(), RIB_ROOT_AND_PLATE, 2.0,
         "The root fillets and two convex plate edges meeting them where the "
         "rib ends flush: OCCT fails at any radius.",
         overflow="D6", accepts=('R1', 'R2', 'R3', 'R5', 'R6')),
    Case("rib-top", lambda: _ribbed_plate(), TOP_EDGES, 0.6,
         "Both top edges of a 1 mm rib at 0.6: the fillets overlap.",
         overflow="D3", accepts=('R4', 'R5')),
    Case("shell-rim", _shelled(-1.0), _flat_at(20), 0.4,
         "Both edges of a 1 mm rim at 0.4."),
    Case("shell-rim-oversized", _shelled(-1.0), _flat_at(20), 1.5,
         "Rim edges of a 1 mm wall at 1.5: wider than the wall.",
         overflow="D3", accepts=('R4', 'R5')),
    Case("shell-outer", _shelled(-1.0), SHELL_OUTER_EDGES, 3.0,
         "Outside edges of a 1 mm-walled box."),
    Case("shell-outer-through-wall", _shelled(-1.0), SHELL_OUTER_EDGES, 9.0,
         "Outside edges at 9 mm on a 1 mm wall: the fillet cuts through the wall. "
         "BRepCheck passes; only the BOP check sees the self-intersection.",
         "OCCT #1769 class",
         overflow="D3", accepts=('R5', 'refuse')),
    Case("shell-outer-oversized", _shelled(-1.0), SHELL_OUTER_EDGES, 11.0,
         "Outside edges past half the box.",
         overflow="D3", accepts=('R5', 'refuse')),
    Case("shell-inner", _shelled(-1.0), SHELL_INNER_EDGES, 3.0,
         "Concave inside edges of an open box."),
    Case("shell-all-edges-2mm", _shelled(-2.0), ALL_EDGES, 0.9,
         "Every edge of a 2 mm-walled box, just under half the wall.", "OCCT #1808"),
    Case("shell-all-edges-2mm-half-wall", _shelled(-2.0), ALL_EDGES, 1.0,
         "Every edge of a 2 mm wall at exactly half the wall.", "OCCT #1808",
         overflow="D3", accepts=('R4', 'R5')),
    Case("shell-all-edges-4mm-oversized", _shelled(-4.0), ALL_EDGES, 3.0,
         "Every edge of a 4 mm wall at 3: rim fillets overlap.", "OCCT #1808",
         overflow="D3", accepts=('R4', 'R5', 'refuse')),
    Case("shell-outward-all-edges", _shelled(1.0), ALL_EDGES, 0.4,
         "Thickened outwards, every edge at 0.4.",
         overflow="D3", accepts=('R5', 'refuse')),

    # Holes and pockets
    Case("plate-hole-top-edges", _plate_with_hole(10), STRAIGHT_TOP_EDGES, 4.0,
         "Top edges of a plate with a hole well clear of them."),
    Case("plate-hole-near-edge", _plate_with_hole(4.5), TOP_EDGES, 2.0,
         "The hole is 1.5 mm from the side; radius 2 does not fit.",
         overflow="D4", accepts=('R1', 'R2', 'R5')),
    Case("pocket-floor", lambda: _pocket(), _flat_at(5), 2.0,
         "Concave floor edges of a pocket."),
    Case("pocket-floor-oversized", lambda: _pocket(), _flat_at(5), 5.5,
         "Floor fillet taller than the 5 mm pocket walls.",
         overflow="D2", accepts=('R2', 'R3', 'R5')),
    Case("sphere-pocket", lambda: _sphere_pocket(), ALL_EDGES, 1.0,
         "Spherical scoop out of a box corner."),
    Case("sphere-pocket-large", lambda: _sphere_pocket(), ALL_EDGES, 2.5,
         "Spherical scoop, larger radius."),

    # Bosses and fused bodies
    Case("boss-root", lambda: _boss(), CIRCLES_AT(5), 2.0,
         "Concave fillet round the foot of a cylinder on a plate."),
    Case("boss-root-oversized", lambda: _boss(), CIRCLES_AT(5), 6.0,
         "Foot fillet taller than the 5 mm boss. Silently invalid.",
         overflow="D2", accepts=('R3', 'R5')),
    Case("l-bracket-inner-corner", _l_bracket(), ALL_EDGES, 2.0,
         "Fused L shape, convex and concave edges.", "Abundance #1934"),
    Case("l-bracket-large", _l_bracket(), ALL_EDGES, 4.0, "Fused L shape, larger radius."),
    Case("l-bracket-unsplit", _l_bracket(split=False), ALL_EDGES, 2.0,
         "Fused without removeSplitter: split faces stay."),
    Case("coplanar-boxes-unsplit", lambda: _coplanar_boxes(), ALL_EDGES, 2.0,
         "Two boxes side by side, the seam edges still there."),
    Case("step-sliver", lambda: _stepped(), TOP_EDGES, 1.0,
         "A 0.05 mm step in the top face. Rolled over the step's nose (R3), "
         "the part is unchanged past the blends; removing the step changes it.",
         overflow="D5", accepts=('R1', 'R3', 'R5')),
    Case("step-sliver-all-edges", lambda: _stepped(), ALL_EDGES, 1.0,
         "Every edge, including the 0.05 mm step.",
         overflow="D5", accepts=('R1', 'R5')),
    Case("pipe-cross", lambda: _pipe_cross(), INTERSECTION_EDGES, 1.0,
         "Two equal pipes crossing."),
    Case("pipe-tee", _pipe_tee(3), INTERSECTION_EDGES, 1.0, "A smaller pipe branching off."),
    Case("pipe-tee-equal", _pipe_tee(5), INTERSECTION_EDGES, 1.0,
         "An equal pipe branching off: the saddle meets the tangent line."),
    Case("boss-on-drum", lambda: _boss_on_drum(), INTERSECTION_EDGES, 1.0,
         "A small pin out of a drum's side."),

    # Curved and freeform
    Case("cylinder-rim", _cylinder(), ALL_EDGES, 1.5, "Circular edges, seam handling."),
    Case("cylinder-rim-near-radius", _cylinder(), ALL_EDGES, 4.9,
         "Radius approaching the cylinder radius."),
    Case("d-prism-all-edges", _d_prism(), ALL_EDGES, 1.0,
         "Half a cylinder: arcs, a flat and seams down the cylinder meet at "
         "its corners."),
    Case("cone-point", _cone(5, 0, 10), ALL_EDGES, 1.0, "Base of a pointed cone."),
    Case("cone-frustum", _cone(5, 2, 10), ALL_EDGES, 1.5, "Both rims of a frustum."),
    Case("star-points", lambda: _star(), VERTICAL_EDGES, 1.0,
         "Sharp 36-degree points and reflex valleys."),
    Case("star-all-edges", lambda: _star(), ALL_EDGES, 1.0, "Every edge of the star."),
    Case("spline-slab", lambda: _spline_slab(), ALL_EDGES, 1.0,
         "A B-spline outline extruded."),
    Case("rounded-slab-top", lambda: _rounded_slab(), TOP_EDGES, 3.0,
         "Top edges of a rounded rectangle at the corner radius: tangent chain."),
    Case("rounded-slab-top-smaller", lambda: _rounded_slab(), TOP_EDGES, 2.4,
         "The same chain at a radius under the corner radius."),
    Case("rounded-slab-top-growing", lambda: _rounded_slab(), TOP_EDGES, _growing(1.0, 0.25),
         "A tangent chain with a different radius on every edge."),

    # Beyond stock: radius laws and G2 sections (surface-built)
    Case("law-bulge", _box(20, 10, 10), FRONT_LEFT_UPRIGHT,
         _law([(0, 1), (0.5, 3), (1, 1)]),
         "A radius law through three points: 1, 3, 1."),
    Case("law-ramp-concave", lambda: _pocket(), lambda s: _flat_at(5)(s)[:1],
         _law([(0, 0.5), (0.3, 1), (1, 3)]),
         "A rising law on one concave pocket-floor edge."),
    Case("g2-constant", _box(20, 10, 10), FRONT_LEFT_UPRIGHT, _law([(0, 2)], "g2"),
         "A curvature-continuous section at a constant size."),
    Case("g2-box-all-edges", _box(), ALL_EDGES, _law([(0, 2)], "g2"),
         "A curvature-continuous section on every edge: eight corner patches."),
    Case("g2-box-mixed-radii", _box(), ALL_EDGES, _g2_cycling(1.0, 2.0, 3.0),
         "G2 on every edge at 1, 2 and 3: corners of different sizes, their "
         "blends' ends slanted."),
    Case("g2-law-l-bracket", _l_bracket(), L_INSIDE_UPRIGHT,
         _law([(0, 2), (0.5, 4), (1, 2)], "g2"),
         "G2 with a law in the crook of an L."),
    Case("law-on-a-circle", _cylinder(), lambda s: CIRCLES_AT(20)(s),
         _law([(0, 1), (0.5, 2), (1, 1)]),
         "A law round a cylinder's rim, 1 to 2 and back: swept."),
    Case("law-on-a-circle-not-closing", _cylinder(), lambda s: CIRCLES_AT(20)(s),
         _law([(0, 1), (1, 2)]),
         "A law round a rim that ends at another size than it starts: no blend can."),
    Case("law-on-a-spline-outline", _smooth_outline,
         lambda s: [e for e in _flat_at(5)(s) if _curve_type(e) == "Part::GeomBSplineCurve"],
         _law([(0, 0.5), (0.3, 1.5), (0.7, 0.8), (1, 0.5)]),
         "An uneven law round a smooth spline outline: swept, and sewn in."),
    Case("law-on-a-wavy-wall", _wavy_wall,
         lambda s: [e for e in _flat_at(8)(s) if _curve_type(e) == "Part::GeomBSplineCurve"],
         _law([(0, 0.5), (0.3, 1.5), (0.7, 0.8), (1, 0.5)]),
         "An uneven law along an open spline edge: swept past its ends, trimmed at its walls."),
    Case("g2-spline-foot-into-bosses", _wavy_foot_into_bosses,
         lambda s: [e for e in _flat_at(0)(s) if _curve_type(e) == "Part::GeomBSplineCurve"],
         _law([(0, 1.0)], "g2"),
         "A G2 section along a spline foot ending on a boss at each end: trimmed at both."),
    Case("law-at-leaning-walls", _leaning_block,
         lambda s: [e for e in _flat_at(8)(s) if e.BoundBox.YMax < 1e-9],
         _law([(0, 0.5), (1, 1.5)]),
         "A ramp along an edge whose end walls lean out: cut, its ends left a sliver."),
    Case("law-into-a-boss", _rib_into_boss,
         lambda s: [e for e in _flat_at(11)(s) if e.Length > 5],
         _law([(0, 0.4), (1, 0.9)]),
         "A ramp along a rib's top edges, into a taller boss: cut, it left a sliver."),
    Case("g2-corner-into-a-boss", _block_into_boss,
         lambda s: [e for e in s.Edges if any(
             (x.Point - _v(0, 0, 8)).Length < 1e-6 for x in e.Vertexes)],
         _law([(0, 1.0)], "g2"),
         "A G2 corner whose front edge runs on into a boss: patched, and ended on it."),
    Case("law-into-a-rounded-upright", _rounded_upright,
         lambda s: [e for e in _along(0, 8)(s) if e.Length > 10], _law([(0, 0.8), (1, 1.2)]),
         "A ramp along an edge running on into a rounded upright: takes the run, as OCCT does."),
    Case("top-into-a-tangent-boss", _tangent_boss,
         lambda s: [e for e in _along(0, 8)(s) if e.Length > 10], 1.0,
         "A top edge ending on a taller boss its front face is tangent to: kept "
         "behind the boss, which a square end notched."),
    Case("g2-on-a-three-walled-point", _three_walled_point,
         lambda s: [e for e in _along(0, 8)(s) if e.Length > 15], _law([(0, 1.0)], "g2"),
         "A G2 section ending where three walls meet, at a point: trimmed at all three."),
    Case("law-into-a-three-walled-dent", _three_walled_dent_foot,
         lambda s: [e for e in _along(0, 0)(s) if 15 < e.Length < 21],
         _law([(0, 0.7), (1, 1.2)]),
         "A law at a foot ending in a dent of three walls: runs on into it to meet all three."),
    Case("g2-boss-root", lambda: _boss(), CIRCLES_AT(5), _law([(0, 1.5)], "g2"),
         "A curvature-continuous section at the foot of a boss: concave, swept."),
    Case("law-at-a-corner", _box(), CORNER_EDGES, _law([(0, 1), (1, 2)]),
         "Laws on three edges meeting at a corner: needs a corner patch."),
    Case("law-round-a-d", _d_prism(), ALL_EDGES, _law_on_arcs([(0, 1), (0.5, 2), (1, 1)]),
         "A law round a half cylinder's arcs, into corners with its flat and "
         "seams: curved edges at a corner."),

    # Requests that do not fit as asked: the bridge plan's overflow classes
    Case("blind-hole-near-edge", lambda: _blind_hole(4.5, 5), TOP_EDGES, 2.0,
         "A blind hole 1.5 mm from the side; radius 2 runs into it.",
         overflow="D4", accepts=("R1", "R2", "R5")),
    Case("slot-near-edge", lambda: _slot_near_edge(), FRONT_TOP, 2.5,
         "A through slot 1.5 mm behind the front edge.",
         overflow="D4", accepts=("R1", "R2", "R5")),
    Case("boss-near-edge", lambda: _boss_near_edge(), FRONT_TOP, 3.0,
         "A small pin standing 1.5 mm behind the front edge.",
         overflow="D4", accepts=("R1", "R5")),
    Case("hole-near-corner", lambda: _hole_near_corner(), TWO_TOP_EDGES_AT_ORIGIN, 3.0,
         "A hole 1.5 mm in from a corner; both corner top edges at 3.",
         overflow="D4", accepts=("R1", "R2", "R5")),
    Case("hole-through-edge", _hole_through_edge, _along(0, 20), 1.5,
         "A 2 mm hole through the front top edge, both pieces at 1.5: one edge.",
         overflow="D4", accepts=("R1",)),
    Case("hole-through-wall-foot", _hole_through_foot, _along(10, 3), 1.5,
         "A 2 mm hole through a wall's foot, both pieces at 1.5: the hole cuts the fillet.",
         overflow="D4", accepts=("R1",)),
    Case("hole-by-a-wall-foot", _hole_by_foot, _along(10, 3), 1.5,
         "A hole in the plate 1 mm before a wall, the foot at 1.5: left open.",
         overflow="D4", accepts=("R1",)),
    Case("hole-by-a-boss-root", _hole_by_boss,
         lambda s: [e for e in CIRCLES_AT(3)(s) if e.Curve.Radius > 1], 1.5,
         "A hole in the plate 0.3 mm from a boss's foot, the foot at 1.5: left open.",
         overflow="D4", accepts=("R1",)),
    Case("law-through-a-hole", _hole_through_edge, _along(0, 20),
         _law([(0, 1.2), (0.5, 1.8), (1, 1.2)]),
         "A law along an edge a 2 mm hole splits: over the whole edge.",
         overflow="D4", accepts=("R1",)),
    Case("step-0.2", _step(0.2), TOP_EDGES, 1.0,
         "A 0.2 mm step in the top face, every top edge at 1.",
         overflow="D5", accepts=("R1", "R3", "R5")),
    Case("wall-foot-oversized", _wall_on_plate(), WALL_FOOT, 4.0,
         "Concave fillets at the foot of a 3 mm wall, 4 mm tall.",
         overflow="D2", accepts=("R2", "R3", "R5")),
    Case("pocket-one-floor-edge-oversized", lambda: _pocket(),
         lambda s: _flat_at(5)(s)[:1], 5.5,
         "One pocket floor edge, taller than the 5 mm wall.",
         overflow="D2", accepts=("R2", "R3", "R5")),
    Case("tapered-rib-top", lambda: _tapered_rib(), TOP_EDGES, 0.6,
         "Both top edges of a rib with draft, 1 mm across the top, at 0.6: the "
         "fillets overlap, and the walls are not square to the top.",
         overflow="D3", accepts=('R4', 'R5')),
    Case("rib-top-2mm", _wall_on_plate(2.0, 8.0), TOP_EDGES, 1.2,
         "Both top edges of a 2 mm rib at 1.2: they overlap.",
         overflow="D3", accepts=("R4", "R5")),
    Case("slot-floor-overlap", _slot(), SLOT_FLOOR, 1.5,
         "Both floor edges of a 2 mm slot at 1.5: they overlap.",
         overflow="D3", accepts=("R4", "R5")),
    Case("plate-front-overlap", _box(30, 30, 2), FRONT_LONG_EDGES, 1.5,
         "Top and bottom front edges of a 2 mm plate at 1.5.",
         overflow="D3", accepts=("R4", "R5")),
    Case("rounded-slab-top-oversized", lambda: _rounded_slab(), TOP_EDGES, 3.5,
         "Top chain of a rounded slab past its 3 mm corner radius: rolls over "
         "the corners' smooth edges (D1), which OCCT handles itself."),

    # Across several flats
    Case("polygon-top-outline", _faceted_cylinder(16), _flat_at(6), 2.0,
         "The top outline of a 16-sided pad at 2: each edge meets the next at "
         "a shallow corner, and its fillet takes a fifth of its radius there."),
    Case("polygon-top-outline-large", _faceted_cylinder(16), _flat_at(6), 5.0,
         "The same outline at 5, more than the 3.1 mm flats are wide."),
    Case("polygon48-top-outline", _faceted_cylinder(48), _flat_at(6), 3.0,
         "A 48-sided pad's top outline at 3: flats 1 mm wide."),
    Case("polygon-uprights", _faceted_cylinder(16), VERTICAL_EDGES, 3.0,
         "Every crease up the side of a 16-sided pad at 3."),
    Case("faceted-arch-creases", _faceted_arch(), ARCH_CREASES, 1.0,
         "Every crease of an arch of eight 1.6 mm flats at 1: shallow creases, "
         "a fillet meeting each flat a fifth of its radius away."),
    Case("faceted-arch-one-crease", _faceted_arch(), ARCH_TOP_CREASE, 6.0,
         "One crease of the arch at 6, nearly four times the flats' width."),
    Case("faceted-arch-creases-oversized", _faceted_arch(), ARCH_CREASES, 6.0,
         "Every crease of the arch at 6: the fillets overlap, on a wall only "
         "8 wide.",
         overflow="D3", accepts=("R4", "R5", "refuse")),
    Case("roof-eave", _roof, _at_xz(20, 10), 4.0,
         "The eave of a roof of four shallow flats at 4, over twice the first "
         "flat's 1.6: it crosses onto the next."),
    Case("chamfer-lower-edge-oversized", _chamfered_block, _at_xz(20, 9), 4.0,
         "The lower edge of a 1 mm chamfer at 4: the fillet runs off the "
         "chamfer, over its 45 degree crease onto the top.",
         overflow="D2", accepts=("R2", "R3", "R5")),
    Case("wall-foot-on-stairs", _stair_foot, _at_xz(17, 6.6), 3.0,
         "Concave, the foot of a wall on a floor of 1 mm treads at 3: the "
         "fillet runs off the top tread, over the step.",
         overflow="D2", accepts=("R2", "R3", "R5")),

    # Upstream repros
    Case("sewn-half-cylinders", _sewn_half_cylinders(0.0), SEWN_SEAM, 75.0,
         "The untilted control.", "OCCT #1769"),
    Case("sewn-half-cylinders-tilted", _sewn_half_cylinders(-0.0002), SEWN_SEAM, 75.0,
         "A 0.0002 tilt: IsDone() true, the result invalid with a fillet face "
         "missing.", "OCCT #1769"),
    Case("occt-1808-all-edges", _brep("occt-1808"), ALL_EDGES, 1.0,
         "The reporter's model: every edge of an open-topped tray at 1. An "
         "access violation on 1.1.1; fails loudly on 26.3. The wall is 1 mm, so "
         "the rim's blends overlap past 0.5.", "OCCT #1808",
         overflow="D3", accepts=("R4", "R5")),
    Case("occt-1822-oversized", _brep("occt-1822"), _edges(4, 7, 21, 10), 35.0,
         "The reporter's model: four edges at 35, past the 20 they can take. "
         "An access violation on 26.3 and 1.1.1.", "OCCT #1822",
         overflow="D3", accepts=("R4", "R5", "refuse")),
    Case("occt-1701-equal-radius", _brep("occt-1701"), _edges(6), 1.3,
         "The reporter's model: a concave edge ending on a 1.3 root fillet, "
         "blended at 1.3.", "OCCT #1701"),
    Case("occt-1701-near-radius", _brep("occt-1701"), _edges(6), 1.35,
         "The same edge at 1.35, the reporter's control.", "OCCT #1701"),
]


#: Where a case's request, as chamfers, does not fit as its fillets do: a
#: chamfer meets each face its distance away (a fillet r cot(a/2): less on an
#: obtuse edge, more on an acute one), and has no arc to ride a cliff's edge
#: with (R3); its counterpart is the flat across the narrow face (R4).
CHAMFER_LABELS = {
    # A cliff or a sliver: the flat across the narrow face, not R3.
    "pocket-floor-oversized": ("D2", ("R2", "R4", "R5")),
    "boss-root-oversized": ("D2", ("R2", "R4", "R5")),
    "wall-foot-oversized": ("D2", ("R2", "R4", "R5")),
    "pocket-one-floor-edge-oversized": ("D2", ("R2", "R4", "R5")),
    "chamfer-lower-edge-oversized": ("D2", ("R2", "R4", "R5")),
    "wall-foot-on-stairs": ("D2", ("R2", "R4", "R5")),
    "step-sliver": ("D5", ("R1", "R4", "R5")),
    "step-sliver-all-edges": ("D5", ("R1", "R4", "R5")),
    "step-0.2": ("D5", ("R1", "R4", "R5")),
    # Fits as a chamfer: stock's is valid.
    "rib-root-meets-plate-edge": ("", ()),
    # Fits as fillets, which reach less than their radius on an obtuse edge;
    # chamfers reach their full distance and meet over the narrow faces.
    "polygon-uprights": ("D3", ("R4", "R5")),
    "faceted-arch-creases": ("D3", ("R4", "R5")),
    # Runs off its flat at a crease the fillet rolls over.
    "faceted-arch-one-crease": ("D2", ("R4", "R5")),
    # Past the corners' radius: a fillet rolls over the corners' smooth
    # edges, a chamfer's far line on the top would meet itself past their
    # centres.
    "rounded-slab-top-oversized": ("D3", ("R5",)),
    # Fits as chamfers: the outward corners are rounded, their seams have
    # nothing to cut, and every chamfer has the room on its faces (0.4 on a
    # 1 mm rim); the inside meets the rim at mixed corners, built as stock's.
    "shell-outward-all-edges": ("", ()),
}

CASES = [dataclasses.replace(case, chamfer_overflow=CHAMFER_LABELS[case.name][0],
                             chamfer_accepts=CHAMFER_LABELS[case.name][1])
         if case.name in CHAMFER_LABELS else case for case in CASES]


def _case(name):
    for case in CASES:
        if case.name == name:
            return case
    raise KeyError(name)


def specs_for(case, shape):
    edges = case.select(shape)
    if callable(case.radius):
        return [(edge, case.radius(i, edge)) for i, edge in enumerate(edges)]
    return [(edge, case.radius) for edge in edges]


def build(name):
    """Instantiate one case. Returns ``(shape, specs, note)``."""
    case = _case(name)
    shape = case.build()
    return shape, specs_for(case, shape), case.note


def names():
    return [case.name for case in CASES]

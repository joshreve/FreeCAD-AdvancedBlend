"""Blend cases, including ones stock FreeCAD gets wrong.

Each case is ``(name, build_shape, edge_selector, radius, note)``. Cases marked
STOCK-FAILS are reproductions of real failures, either from upstream reports or
observed directly on the installed build.
"""


def _box(length=10.0, width=10.0, height=10.0):
    import Part
    return lambda: Part.makeBox(length, width, height)


def _cylinder(radius=5.0, height=20.0):
    import Part
    return lambda: Part.makeCylinder(radius, height)


def _l_bracket():
    import Part

    def build():
        a = Part.makeBox(40, 10, 25)
        b = Part.makeBox(10, 40, 25)
        return a.fuse(b).removeSplitter()
    return build


def _thin_plate():
    import Part
    return lambda: Part.makeBox(50, 50, 1.5)


def ALL_EDGES(shape):
    return list(shape.Edges)


def FIRST_EDGE(shape):
    return [shape.Edges[0]]


def VERTICAL_EDGES(shape):
    """Edges running through the thickness - the thin-plate corner case."""
    return [
        e for e in shape.Edges
        if abs(e.Vertexes[0].Point.x - e.Vertexes[-1].Point.x) < 1e-7
        and abs(e.Vertexes[0].Point.y - e.Vertexes[-1].Point.y) < 1e-7
        and e.Length > 1e-7
    ]


CASES = [
    (
        "box-single-edge-small",
        _box(), FIRST_EDGE, 1.0,
        "Baseline. Must always pass.",
    ),
    (
        "box-all-edges-modest",
        _box(), ALL_EDGES, 2.0,
        "All 12 edges, comfortable radius. Stock handles this.",
    ),
    (
        "box-all-edges-oversized",
        _box(), ALL_EDGES, 6.0,
        "STOCK-FAILS: observed on FreeCAD 1.1.1 to return isValid()==False with "
        "no exception. Upstream this class crashes (OCCT #1808, #1822). "
        "Must be refused by preflight, never built.",
    ),
    (
        "box-all-edges-at-limit",
        _box(), ALL_EDGES, 4.999,
        "Right at half the box. Should be refused, not attempted.",
    ),
    (
        "box-all-edges-equal-adjacent",
        _box(), ALL_EDGES, 3.0,
        "Every adjacent pair shares a radius - the #1701 vertex-tolerance case.",
    ),
    (
        "thin-plate-edges",
        _thin_plate(), VERTICAL_EDGES, 0.6,
        "Thin wall: radius near the plate thickness.",
    ),
    (
        "thin-plate-oversized",
        _thin_plate(), VERTICAL_EDGES, 2.0,
        "STOCK-FAILS: radius exceeds plate thickness. Must be refused.",
    ),
    (
        "l-bracket-inner-corner",
        _l_bracket(), ALL_EDGES, 2.0,
        "Fused L shape. Face merging on fused shapes breaks fillets (#1934).",
    ),
    (
        "cylinder-rim",
        _cylinder(), ALL_EDGES, 1.5,
        "Circular edges, seam handling.",
    ),
    (
        "cylinder-rim-oversized",
        _cylinder(), ALL_EDGES, 4.9,
        "Radius approaching the cylinder radius.",
    ),
]


def build(name):
    """Instantiate one case. Returns ``(shape, specs, note)``."""
    for case_name, builder, selector, radius, note in CASES:
        if case_name == name:
            shape = builder()
            specs = [(edge, radius) for edge in selector(shape)]
            return shape, specs, note
    raise KeyError(name)


def names():
    return [case[0] for case in CASES]

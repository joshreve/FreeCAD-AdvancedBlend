# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Why doesn't a blend fit? Contact lines, fit radius and overflow class.

A blend of radius ``r`` on a straight edge between two flat faces touches each
face along a *contact line*: the edge moved into the face by the setback
``r / tan(wedge / 2)`` (``r`` on a right-angled box edge). The blend fits as
asked only if both contact lines stay on their faces, and short of any other
blend's contact line coming the other way.

So, at stations along the edge, walk into each face, at right angles to the
edge, until something is hit. The distance gives the *fit radius* at that
station, and what was hit gives the class (the bridge plan's D1-D6):

====  =======================================================================
D1    a smooth edge, onto a continuing face (rolls over; OCCT handles it)
D2    a sharp edge where the face ends: a cliff
D3    another requested blend's edge: the two blends overlap
D4    an obstacle inside the face: an edge of one of its holes or bosses
D5    a sliver: across the edge hit is a face far narrower than the radius
D6    nothing: it fits, but OCCT failed anyway (set by the caller)
====  =======================================================================

Stations are spread along the edge, with one more opposite each edge inside
the faces (a small hole between stations would be missed). Measured: straight
edges between flat faces, and circles where a cylinder
meets a flat face square to its axis (a boss's root or top, a hole's rim).
Anything else reports ``None`` and the caller falls back on ``feasibility``'s
neighbour bound.
"""
import math
from dataclasses import dataclass, field

from freecad.blend import geometry

#: Stations along the edge, as fractions of it. The ends are left out: there
#: the walk runs along the neighbouring edge, which ``feasibility`` covers.
STATIONS = tuple(0.03 + 0.94 * i / 10 for i in range(11))

#: Across the edge hit, a face narrower than this fraction of the radius is a
#: sliver (D5) rather than a cliff (D2).
SLIVER = 0.5

SMOOTH, CLIFF, OVERLAP, OBSTACLE, SLIVER_CLASS, OCCT = "D1", "D2", "D3", "D4", "D5", "D6"

NAMES = {
    SMOOTH: "rolls over a smooth edge",
    CLIFF: "runs off the face at a sharp edge",
    OVERLAP: "overlaps another blend",
    OBSTACLE: "runs into a hole or boss in the face",
    SLIVER_CLASS: "crosses a sliver face",
    OCCT: "fits, but the kernel failed",
}


@dataclass
class Side:
    """What one support face allows along the edge."""
    face: object
    inward: object        # unit vector in the face, away from the edge
    setback: float        # contact line distance per unit radius
    widths: list          # distance to the first thing hit, per station
    blockers: list        # what was hit, per station (an edge, or None)
    kinds: list           # its class, per station
    directions: list = field(default_factory=list)  # the walk's direction, per station


@dataclass
class Diagnosis:
    edge: object
    radius: float
    fit: float | None = None                      # the largest radius that fits
    fits: list = field(default_factory=list)      # fit radius per station
    kind: str = ""                                # D1-D6 where it does not fit
    blocker: object = None                        # the edge in the way
    face: object = None                           # on this support face
    where: float | None = None                    # station (0-1) of the worst point
    sides: list = field(default_factory=list)
    stations: list = field(default_factory=list)  # where it was measured (0-1)

    @property
    def measured(self):
        return self.fit is not None

    @property
    def fits_as_asked(self):
        # Strictly: a contact line that just reaches the face's edge is where
        # OCCT fails (a 10 mm box at 5, a boss root touching the plate's side).
        return self.fit is None or self.radius < self.fit - 1e-9

    def text(self):
        if self.fit is None:
            return "not measured"
        if self.fits_as_asked:
            return "fits (up to %.3g)" % self.fit
        return "%s: fits up to %.3g" % (NAMES.get(self.kind, self.kind), self.fit)


def _inward(face, edge, point):
    """The unit direction in ``face``, at right angles to ``edge``, into the face."""
    import Part

    direction = edge.tangentAt(edge.Curve.parameter(point))
    normal = face.normalAt(*face.Surface.parameter(point))
    inward = normal.cross(direction)
    inward.normalize()
    step = max(1e-4, edge.Length * 1e-4)
    if not face.isInside(point + inward * step, 1e-7, True):
        inward = -inward
    if not face.isInside(point + inward * step, 1e-7, True):
        probe = Part.Vertex(point + inward * step)
        if face.distToShape(probe)[0] > 1e-6:
            return None
    return inward


def _walk(face, edge, point, inward, reach):
    """Distance from ``point`` along ``inward`` to the first edge of ``face``."""
    import Part

    ray = Part.LineSegment(point, point + inward * reach).toShape()
    best, hit = None, None
    for other in face.Edges:
        if other.isSame(edge) or geometry.shares_vertex(other, edge):
            # A neighbour at either end is the corner's business (where the
            # blend meets the next one, or ends), not the contact line's.
            continue
        distance, pairs, _info = ray.distToShape(other)
        if distance > 1e-6:
            continue
        for on_ray, _on_edge in pairs:
            along = (on_ray - point).Length
            if along < 1e-6:
                continue  # the far end of a neighbour at the station itself
            if best is None or along < best:
                best, hit = along, other
    return best, hit


def _across_disk(face, edge, point, inward):
    """Walking a flat face toward a circle's centre, the same blend comes the
    other way: its contact circle shrinks to a point. The chord's length, to
    be shared like any overlap; ``None`` when the walk heads outward."""
    if edge.Curve.TypeId != "Part::GeomCircle" or face.Surface.TypeId != "Part::GeomPlane":
        return None
    to_centre = edge.Curve.Center - point
    along = to_centre.dot(inward)
    if along <= 1e-9:
        return None
    return 2.0 * along


def _requested(edge, specs):
    for spec in specs:
        if spec[0].isSame(edge):
            return spec
    return None


def _far_width(shape, face, blocker, point):
    """How wide the face across ``blocker`` is, walking on from ``point``."""
    across = [f for f in geometry.adjacent_faces(shape, blocker) if not f.isSame(face)]
    if not across or across[0].Surface.TypeId != "Part::GeomPlane":
        return None
    other = across[0]
    if blocker.Curve.TypeId != "Part::GeomLine":
        return None
    inward = _inward(other, blocker, point)
    if inward is None:
        return None
    width, _hit = _walk(other, blocker, point, inward, shape.BoundBox.DiagonalLength)
    return width


def _is_smooth(shape, face, blocker):
    faces = geometry.adjacent_faces(shape, blocker)
    angle = geometry.wedge_angle(shape, blocker) if len(faces) == 2 else None
    return angle is not None and abs(angle - math.pi) < geometry.TANGENT_ANGLE


def _classify(shape, face, blocker, point, radius, specs, width):
    """What the walk into ``face`` ran into, in the order that decides the remedy.

    An obstacle comes first even when its own edge is requested too (a hole's
    rim): what is in the way is the hole, not the other blend. A face narrower
    than half the radius is a sliver whatever bounds it.
    """
    if blocker is None:
        return ""
    if _in_feature(shape, face, blocker, specs):
        return OBSTACLE
    if width is not None and width < radius * SLIVER:
        return SLIVER_CLASS
    if _requested(blocker, specs) is not None:
        return OVERLAP
    if _is_smooth(shape, face, blocker):
        return SMOOTH
    far = _far_width(shape, face, blocker, point)
    if far is not None and far < radius * SLIVER:
        return SLIVER_CLASS
    return CLIFF


def _in_feature(shape, face, blocker, specs):
    """Is ``blocker`` the rim of a hole or boss inside ``face``?

    An edge of an inner loop is, unless it is requested and its walls dwarf the
    face: the rim of a shelled box is an annulus whose inner loop opens onto
    the cavity, and the blend there meets the inner rim's blend (D3).
    """
    loop = next((w for w in face.Wires if any(e.isSame(blocker) for e in w.Edges)), None)
    if loop is None or loop.isSame(face.OuterWire):
        return False
    if _requested(blocker, specs) is None:
        return True
    walls = []
    for edge in loop.Edges:
        for other in geometry.adjacent_faces(shape, edge):
            if not other.isSame(face) and not any(other.isSame(w) for w in walls):
                walls.append(other)
    return sum(w.Area for w in walls) < face.Area


def feature_faces(shape, face, blocker):
    """The faces of the hole or boss whose rim is ``blocker``.

    Start from the walls standing on the rim and grow across their edges. A
    face that holds the feature as one of its *inner* loops is a host, like
    ``face`` itself (the far side of a through hole); a face whose *outer* loop
    it reaches is part of the feature (a blind hole's floor, a boss's top).
    """
    loop = _loop_of(face, blocker)
    if loop is None:
        return []
    found, frontier = [], []
    for edge in loop.Edges:
        for other in geometry.adjacent_faces(shape, edge):
            if not other.isSame(face) and not _contains(found, other):
                found.append(other)
                frontier.append(other)
    while frontier:
        current = frontier.pop()
        for edge in current.Edges:
            for other in geometry.adjacent_faces(shape, edge):
                if other.isSame(face) or _contains(found, other):
                    continue
                inner = _loop_of(other, edge)
                if inner is None or not inner.isSame(other.OuterWire):
                    continue  # a host: the feature is a hole in it
                found.append(other)
                frontier.append(other)
    return found


def _loop_of(face, edge):
    return next((w for w in face.Wires if any(e.isSame(edge) for e in w.Edges)), None)


def _contains(faces, face):
    return any(face.isSame(f) for f in faces)


def _setback(inwards):
    wedge = inwards[0].getAngle(inwards[1])
    if wedge <= 1e-6 or wedge >= math.pi - 1e-6:
        return None
    return 1.0 / math.tan(wedge / 2.0)


def _stations(edge, faces):
    """``STATIONS``, and the points of the edge nearest each other edge of
    its faces: a hole narrower than the gap between two stations would be
    walked past. Opposite it, the walk runs into its rim."""
    found = set(STATIONS)
    first, last = edge.FirstParameter, edge.LastParameter
    for face in faces:
        for other in face.Edges:
            if other.isSame(edge) or geometry.shares_vertex(other, edge):
                continue
            try:
                _distance, pairs, _info = edge.distToShape(other)
                ts = [(edge.Curve.parameter(on_edge) - first) / (last - first)
                      for on_edge, _on_other in pairs]
            except Exception:
                continue
            found.update(round(t, 9) for t in ts if STATIONS[0] < t < STATIONS[-1])
    return sorted(found)


def _station_point(edge, t):
    first, last = edge.FirstParameter, edge.LastParameter
    return edge.valueAt(first + (last - first) * t)


def measurable(shape, edge):
    try:
        curve = edge.Curve.TypeId
    except Exception:
        return False  # an edge with no curve of its own (a pole, a seam)
    faces = geometry.adjacent_faces(shape, edge)
    if len(faces) != 2:
        return False
    kinds = sorted(f.Surface.TypeId for f in faces)
    if curve == "Part::GeomLine":
        return kinds == ["Part::GeomPlane", "Part::GeomPlane"]
    if curve == "Part::GeomCircle" and kinds == ["Part::GeomCylinder", "Part::GeomPlane"]:
        # A cross-section of the cylinder: square to the edge, the walk is a
        # radial line on the plane and a straight line along the cylinder.
        cylinder = next(f for f in faces if f.Surface.TypeId == "Part::GeomCylinder")
        axis = cylinder.Surface.Axis
        return abs(abs(axis.getAngle(edge.Curve.Axis)) % math.pi) < 1e-6 or \
            abs(axis.getAngle(edge.Curve.Axis) - math.pi) < 1e-6
    return False


def _radius_at(spec, t):
    """The blend's size at ``t``: a chamfer's larger distance there."""
    if geometry.is_chamfer(spec):
        return max(spec[1].at(t))
    if geometry.is_law(spec):
        return spec[1].at(t)
    if len(spec) == 3:
        return spec[1] + (spec[2] - spec[1]) * t
    return spec[1]


def diagnose_edge(shape, spec, specs):
    """Measure one requested blend against its faces and the other requests."""
    edge = spec[0]
    found = Diagnosis(edge=edge, radius=geometry.largest(spec))
    if not measurable(shape, edge):
        return found
    faces = geometry.adjacent_faces(shape, edge)
    reach = shape.BoundBox.DiagonalLength
    middle = _station_point(edge, 0.5)
    inwards = [_inward(face, edge, middle) for face in faces]
    if None in inwards:
        return found
    setback = _setback(inwards)
    if setback is None:
        return found
    setbacks = [setback, setback]
    if geometry.is_chamfer(spec):
        # A chamfer meets each face its own distance away: per unit of its
        # larger distance, that face's share of it.
        chamfer = spec[1]
        shares = [1.0, chamfer.ratio]
        if geometry.first_index(shape, edge, chamfer) == 1:
            shares.reverse()
        setbacks = [s / max(shares) for s in shares]

    found.stations = stations = _stations(edge, faces)
    for face, inward, setback in zip(faces, inwards, setbacks, strict=True):
        side = Side(face, inward, setback, [], [], [])
        straight = edge.Curve.TypeId == "Part::GeomLine"
        for t in stations:
            point = _station_point(edge, t)
            if not straight:  # square to a circle turns with it
                inward = _inward(face, edge, point)
                if inward is None:
                    side.widths.append(None)
                    side.blockers.append(None)
                    side.kinds.append("")
                    side.directions.append(None)
                    continue
            side.directions.append(inward)
            width, blocker = _walk(face, edge, point, inward, reach)
            chord = _across_disk(face, edge, point, inward)
            if chord is not None and (width is None or chord < width):
                width, blocker = chord, edge
            side.widths.append(width)
            side.blockers.append(blocker)
            side.kinds.append(
                _classify(shape, face, blocker, point, _radius_at(spec, t), specs, width))
        found.sides.append(side)

    worst = None
    for i, t in enumerate(stations):
        point = _station_point(edge, t)
        station = None
        for side in found.sides:
            width = side.widths[i]
            if width is None:
                continue
            allowed = width / side.setback
            other = _requested(side.blockers[i], specs) if side.blockers[i] else None
            if other is not None and side.blockers[i].isSame(edge):
                allowed *= _share_with_itself(spec, edge, point, width,
                                              side.directions[i], t)
            elif other is not None:
                allowed *= _share(spec, other, shape, side, i, point, t)
            if station is None or allowed < station[0]:
                station = (allowed, side, i)
        if station is None:
            found.fits.append(None)
            continue
        found.fits.append(station[0])
        need = _radius_at(spec, t)
        # Worst by shortfall (how far short of the radius asked for), not by
        # the bare number: a law can be small exactly where room is short.
        shortfall = need - station[0]
        if worst is None or shortfall > worst[0]:
            worst = (shortfall, t, station)

    known = [f for f in found.fits if f is not None]
    if not known:
        return found
    found.fit = min(known)
    _shortfall, found.where, (_allowed, side, i) = worst
    if found.fits_as_asked is False or _shortfall > 1e-9:
        found.kind = side.kinds[i]
        found.blocker = side.blockers[i]
        found.face = side.face
    return found


def _share_with_itself(spec, edge, point, chord, direction, t):
    """Across a disk the blend meets itself: share the chord with the radius
    it has where the chord lands (the opposite side, under a law)."""
    landing = point + direction * chord
    first, last = edge.FirstParameter, edge.LastParameter
    there = (edge.Curve.parameter(landing) - first) / (last - first)
    mine, theirs = _radius_at(spec, t), _radius_at(spec, min(1.0, max(0.0, there)))
    return 0.5 if mine + theirs <= 0 else mine / (mine + theirs)


def _share(spec, other, shape, side, i, point, t):
    """The part of the gap this blend may use when another one comes the other way.

    Split in proportion to the two setbacks, so equal radii on equal wedges
    meet in the middle.
    """
    mine = _radius_at(spec, t) * side.setback
    blocker = side.blockers[i]
    theirs_faces = geometry.adjacent_faces(shape, blocker)
    theirs_setback = side.setback
    if geometry.is_chamfer(other):
        theirs_setback = 1.0  # its distance, at most
    elif measurable(shape, blocker):
        mid = _station_point(blocker, 0.5)
        inwards = [_inward(f, blocker, mid) for f in theirs_faces]
        if None not in inwards:
            theirs_setback = _setback(inwards) or side.setback
    theirs = geometry.largest(other) * theirs_setback
    if mine + theirs <= 0:
        return 0.5
    return mine / (mine + theirs)


def diagnose(shape, specs, failed=False):
    """One :class:`Diagnosis` per spec.

    ``failed`` says the solver could not build the request as it stands: a
    measured edge that fits is then classed D6, OCCT's fault rather than the
    geometry's.
    """
    found = [diagnose_edge(shape, spec, specs) for spec in specs]
    if failed:
        for item in found:
            if item.measured and item.fits_as_asked and not item.kind:
                item.kind = OCCT
    return found


def fit_radius(shape, spec, specs):
    """The largest radius that fits, or ``None`` if it could not be measured."""
    return diagnose_edge(shape, spec, specs).fit


def summary(diagnoses, names=None):
    """One line per blend that does not fit as asked."""
    lines = []
    for i, item in enumerate(diagnoses):
        if item.kind and item.kind != OCCT or (item.measured and not item.fits_as_asked):
            label = names[i] if names else "Edge %d" % (i + 1)
            lines.append("%s %s" % (label, item.text()))
    return lines

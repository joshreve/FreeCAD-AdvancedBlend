# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""The strategy solver.

A blend request is not one OCCT call, it is an ordered search. Each strategy is a
plain function ``(shape, specs) -> Part.Shape | None`` sharing one signature; the
solver tries them in order and returns the first result that validates. There is
no engine interface and no pluggable backend - two construction paths is a
dispatch detail, not an architecture.

Two rules are non-negotiable, both learned from upstream crash reports:

* **A fresh maker per attempt.** Rebuilding a failed ``BRepFilletAPI_MakeFillet``
  crashes. Since the Python layer makes a new one per ``makeFillet`` call, that
  means never retrying on a shape object that already failed.
* **Never trust the success flag.** Every candidate goes through ``validate``.
"""

from freecad.blend import bridge, feasibility, geometry, surface
from freecad.blend import validate as validation


class Attempt:
    """One strategy's outcome, kept for the diagnostics panel."""

    def __init__(self, name, shape=None, verdict=None, error=None):
        self.name = name
        self.shape = shape
        self.verdict = verdict
        self.error = error

    @property
    def ok(self):
        return self.shape is not None and bool(self.verdict)

    @property
    def detail(self):
        if self.error:
            return self.error
        if self.verdict is not None:
            return "; ".join(self.verdict.reasons) or "ok"
        return "no result"

    def __repr__(self):
        if self.ok:
            return "<Attempt %s ok>" % self.name
        return "<Attempt %s failed: %s>" % (self.name, self.detail)


class EdgeLost(RuntimeError):
    """An earlier pass consumed an edge a later pass needed."""


def _tangency_chains(shape, specs):
    """Group specs into runs that meet end to end.

    OCCT copes far better with a whole smooth chain at once than with its edges
    in arbitrary order.
    """
    remaining = list(specs)
    chains = []
    while remaining:
        chain = [remaining.pop(0)]
        grew = True
        while grew:
            grew = False
            for position, other in enumerate(remaining):
                if any(geometry.shares_vertex(other[0], spec[0]) for spec in chain):
                    chain.append(remaining.pop(position))
                    grew = True
                    break
        chains.append(chain)
    return chains


def build(shape, specs):
    """One maker for every spec: a fresh ``BRepFilletAPI_MakeFillet``.

    Uniform radii go straight to ``makeFillet``. Mixed radii and tapers need
    per-edge radii, which only ``Part::Fillet`` reaches from Python, so they are
    built by one in a hidden, temporary document. Chamfers the same way, with
    ``makeChamfer`` and ``Part::Chamfer``, their two distances put on the
    faces they were asked for (``geometry.chamfer_faces``).
    """
    chamfers = [geometry.is_chamfer(spec) for spec in specs]
    if any(chamfers):
        if not all(chamfers):
            raise RuntimeError("fillets and chamfers are not built in one go")
        if any(spec[1].law is not None for spec in specs):
            raise RuntimeError("OCCT's chamfer cannot vary along an edge")
        return _chamfer(shape, specs)
    shapes = {geometry.radii(spec) for spec in specs}
    edges = [spec[0] for spec in specs]
    if len(shapes) == 1:
        r1, r2 = shapes.pop()
        if r1 == r2:
            return shape.makeFillet(r1, edges)
        return shape.makeFillet(r1, r2, edges)
    return _part_fillet(shape, specs)


def _chamfer(shape, specs):
    # A cone's apex or a sphere's pole has nothing to cut, and makeChamfer
    # refuses it ("chamfer edge is degenerated") where makeFillet passes by;
    # nor has a seam between faces meeting flat, where it fails outright.
    specs = [spec for spec in specs
             if not _degenerate(spec[0]) and geometry.has_corner(shape, spec[0])]
    if not specs:
        return None
    sizes = [geometry.chamfer_faces(shape, spec[0], spec[1]) for spec in specs]
    edges = [spec[0] for spec in specs]
    if len(set(sizes)) == 1:
        d1, d2 = sizes[0]
        if d1 == d2:
            return shape.makeChamfer(d1, edges)
        return shape.makeChamfer(d1, d2, edges)
    return _part_fillet(shape, specs, "Part::Chamfer", sizes)


def _degenerate(edge):
    return geometry.is_degenerate(edge) or getattr(edge, "Degenerated", False)


def _part_fillet(shape, specs, kind="Part::Fillet", sizes=None):
    import FreeCAD

    sizes = sizes or [geometry.radii(spec) for spec in specs]
    doc = FreeCAD.newDocument("BlendScratch", hidden=True, temp=True)
    try:
        base = doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        fillet = doc.addObject(kind, "Fillet")
        fillet.Base = base
        fillet.Edges = [(_index(shape, spec[0]),) + tuple(size)
                        for spec, size in zip(specs, sizes, strict=True)]
        doc.recompute()
        if "Invalid" in fillet.State or fillet.Shape.isNull():
            raise RuntimeError("%s could not build these sizes" % kind)
        return fillet.Shape.copy()
    finally:
        FreeCAD.closeDocument(doc.Name)


def _index(shape, edge):
    for index, candidate in enumerate(shape.Edges, start=1):
        if candidate.isSame(edge):
            return index
    raise EdgeLost("edge does not belong to the shape")


def _relocate(shape, specs):
    """Specs whose edges are re-found in ``shape`` after an earlier pass."""
    moved = []
    for spec in specs:
        pieces = geometry.locate(shape, spec[0])
        if not pieces:
            raise EdgeLost("an earlier fillet consumed an edge this one needed")
        moved += [(piece,) + tuple(spec[1:]) for piece in pieces]
    return moved


def in_passes(shape, passes):
    """Build ``passes`` one after another, each with a fresh maker."""
    result = shape
    for specs in passes:
        if specs:
            built = build(result, _relocate(result, specs))
            if built is not None:  # None: nothing in this pass to cut
                result = built
    return result


def all_at_once(shape, specs):
    """Fastest path, and correct most of the time."""
    return build(shape, specs)


def by_tangency_chain(shape, specs):
    """Build whole smooth runs together, one run at a time."""
    chains = _tangency_chains(shape, specs)
    if len(chains) < 2:
        return None  # one chain is all_at_once again
    return in_passes(shape, chains)


def largest_first(shape, specs):
    """Sequential, biggest radius first - small fillets tuck into big ones."""
    if len(specs) < 2:
        return None
    ordered = sorted(specs, key=lambda s: -geometry.largest(s))
    return in_passes(shape, [[spec] for spec in ordered])


def defer_equal_adjacent(shape, specs):
    """Separate touching equal-radius edges into different passes (OCCT #1701)."""
    pairs = feasibility.equal_radius_adjacencies(shape, specs)
    if not pairs:
        return None  # nothing to do; let another strategy handle it

    deferred = {j for _, j in pairs}
    first = [s for i, s in enumerate(specs) if i not in deferred]
    second = [s for i, s in enumerate(specs) if i in deferred]
    return in_passes(shape, [first, second])


def pre_healed(shape, specs):
    """Merge split faces first (Abundance #1934), then build all at once."""
    healed = shape.copy()
    healed.fix(1e-7, 1e-7, 1e-7)
    healed = healed.removeSplitter()
    if healed.isSame(shape) or len(healed.Faces) == len(shape.Faces):
        return None
    # A seam between faces that meet flat is what healing takes away.
    specs = [spec for spec in specs if geometry.has_corner(shape, spec[0])]
    moved = _healed(healed, specs)
    return None if moved is None else build(healed, moved)


def _healed(healed, specs):
    """``specs`` on the healed part, where an edge split by a seam is one
    edge again: its halves go to the same edge, which takes one spec, or
    ``None`` when the halves were asked for different sizes."""
    moved = []
    for spec in specs:
        pieces = geometry.locate(healed, spec[0], extended=True)
        if not pieces:
            raise EdgeLost("an earlier fillet consumed an edge this one needed")
        for piece in pieces:
            same = [m for m in moved if m[0].isSame(piece)]
            if not same:
                moved.append((piece,) + tuple(spec[1:]))
            elif tuple(same[0][1:]) != tuple(spec[1:]):
                return None
    return moved


def smallest_first(shape, specs):
    """Last resort: opposite order, which occasionally succeeds where others do not."""
    if len(specs) < 2:
        return None
    ordered = sorted(specs, key=geometry.smallest)
    return in_passes(shape, [[spec] for spec in ordered])


#: The ways to build the blend as asked. Cheapest and most likely first.
PLAIN = (
    all_at_once,
    by_tangency_chain,
    largest_first,
    defer_equal_adjacent,
    pre_healed,
    smallest_first,
    surface.surface_built,
)

#: Then the bridges, which build intermediate geometry so a blend that does
#: not fit as asked can be built exactly (see ``bridge``). An edge a hole
#: splits is rejoined first: the plain ways would each end square at the hole.
ORDER = (bridge.rejoined,) + PLAIN + bridge.EXACT


#: The error of an attempt during which OCCT faulted (see ``geometry.FAULT``).
FAULTED = "the geometry kernel faulted (an access violation); stopped trying in this process"


def faulted(attempts):
    return bool(attempts) and attempts[-1].error == FAULTED


#: Set the first time OCCT faults in this process. FreeCAD survived it, but
#: this process ran the faulting call, so ``isolation.choose`` sends every
#: later request of the session to a worker in auto mode.
_faulted_in_session = False


def faulted_in_session():
    """Has OCCT faulted in this process since it started?"""
    return _faulted_in_session


def is_bridge(strategy):
    return getattr(strategy, "bridge", False)


def applicable(strategy, specs):
    """OCCT's fillet cannot express a radius law or a G2 section, nor its
    chamfer a distance that varies: those are the surface builder's. Of
    the bridges, those that change the part (R1, R2) take chamfers too."""
    if any(geometry.is_chamfer(spec) for spec in specs):
        if is_bridge(strategy) and not getattr(strategy, "chamfers", False):
            return False  # R3 and rolling across ride a ball's arc
        if any(spec[1].law is not None for spec in specs if geometry.is_chamfer(spec)):
            return getattr(strategy, "builds_laws", False)  # OCCT's never varies
        return True
    if any(geometry.is_law(spec) for spec in specs):
        return getattr(strategy, "builds_laws", False)
    return True


def solve(shape, specs, strategies=ORDER, preflight=True):
    """Search for a blend that actually validates.

    Returns ``(shape_or_None, attempts)``. ``attempts`` is the full record, which
    is what lets the UI say *why* a blend failed instead of just that it did.
    """
    attempts = []
    # An edge that runs on into another without a corner takes the run with
    # it, as OCCT's fillet does: nothing there for the blend to end on.
    specs = surface.runs_on(shape, specs)

    warnings = []
    if preflight:
        refusals, warnings = feasibility.check(shape, specs)
        if refusals:
            # Too big to try as asked: OCCT is not asked (that is where the
            # crashes are), but the bridges, which change the problem, may be.
            verdict = validation.Verdict(
                False, [r["reason"] for r in refusals], {"problems": refusals}
            )
            attempts.append(Attempt("preflight", verdict=verdict))
            strategies = [s for s in strategies if is_bridge(s)]
            warnings = []

    for strategy in strategies:
        if not applicable(strategy, specs):
            attempts.append(Attempt(strategy.__name__, error="not applicable"))
            continue
        try:
            candidate = strategy(shape, specs)
            if candidate is None:
                attempts.append(Attempt(strategy.__name__, error="not applicable"))
                continue
            verdict = validation.validate(candidate, source=shape, specs=specs)
        except Exception as exc:
            if isinstance(exc, geometry.KernelFault) or geometry.FAULT in str(exc):
                # Nothing more runs in this process: isolation.choose takes
                # the rest to a worker, and every request after it.
                global _faulted_in_session
                _faulted_in_session = True
                attempts.append(Attempt(strategy.__name__, error=FAULTED))
                return None, attempts
            attempts.append(Attempt(strategy.__name__, error=str(exc)))
            continue

        if warnings:
            verdict.metrics["warnings"] = warnings
        attempts.append(Attempt(strategy.__name__, candidate, verdict))
        if verdict:
            return candidate, attempts

    return None, attempts


def explain(attempts):
    """A short, human-readable account of a failure."""
    if not attempts:
        return "no strategies were tried"

    head = attempts[0]
    tried = [a for a in attempts[1:] if a.detail != "not applicable"]
    if head.name == "preflight":
        text = "Refused before building: " + "; ".join(head.verdict.reasons)
        if tried:
            text += "\nThen tried %d bridge%s:\n" % (len(tried), "s" * (len(tried) > 1))
            text += "\n".join("  - %s: %s" % (a.name, a.detail) for a in tried)
        return text

    tried = [a for a in attempts if a.detail != "not applicable"] or attempts
    lines = ["Tried %d strategies, none produced a valid solid:" % len(tried)]
    for attempt in tried:
        lines.append("  - %s: %s" % (attempt.name, attempt.detail))
    return "\n".join(lines)

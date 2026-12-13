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

from freecad.blend import feasibility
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

    def __repr__(self):
        if self.ok:
            return "<Attempt %s ok>" % self.name
        detail = self.error or (self.verdict.reasons if self.verdict else "no result")
        return "<Attempt %s failed: %s>" % (self.name, detail)


def _tangency_chains(shape, specs):
    """Group edges into runs that meet end to end.

    OCCT copes far better with a whole smooth chain at once than with its edges
    in arbitrary order.
    """
    remaining = list(enumerate(specs))
    chains = []
    while remaining:
        index, (edge, radius) = remaining.pop(0)
        chain = [(index, edge, radius)]
        grew = True
        while grew:
            grew = False
            for position, (other_index, (other_edge, other_radius)) in enumerate(remaining):
                points = [v.Point for _, e, _ in chain for v in e.Vertexes]
                if any(
                    v.Point.distanceToPoint(p) < 1e-7
                    for v in other_edge.Vertexes
                    for p in points
                ):
                    chain.append((other_index, other_edge, other_radius))
                    remaining.pop(position)
                    grew = True
                    break
        chains.append(chain)
    return chains


def all_at_once(shape, specs):
    """Fastest path, and correct most of the time."""
    uniform = {radius for _, radius in specs}
    if len(uniform) == 1:
        return shape.makeFillet(uniform.pop(), [edge for edge, _ in specs])
    result = shape
    for edge, radius in specs:
        result = result.makeFillet(radius, [edge])
    return result


def by_tangency_chain(shape, specs):
    """Build whole smooth runs together, one run at a time."""
    result = shape
    for chain in _tangency_chains(shape, specs):
        radii = {radius for _, _, radius in chain}
        edges = [edge for _, edge, _ in chain]
        if len(radii) == 1:
            result = result.makeFillet(radii.pop(), edges)
        else:
            for _, edge, radius in chain:
                result = result.makeFillet(radius, [edge])
    return result


def largest_first(shape, specs):
    """Sequential, biggest radius first - small fillets tuck into big ones."""
    result = shape
    for edge, radius in sorted(specs, key=lambda s: -s[1]):
        result = result.makeFillet(radius, [edge])
    return result


def defer_equal_adjacent(shape, specs):
    """Separate touching equal-radius edges into different passes (OCCT #1701)."""
    pairs = feasibility.equal_radius_adjacencies(shape, specs)
    if not pairs:
        return None  # nothing to do; let another strategy handle it

    deferred = {j for _, j in pairs}
    first = [s for i, s in enumerate(specs) if i not in deferred]
    second = [s for i, s in enumerate(specs) if i in deferred]

    result = shape
    for batch in (first, second):
        for edge, radius in batch:
            result = result.makeFillet(radius, [edge])
    return result


def smallest_first(shape, specs):
    """Last resort: opposite order, which occasionally succeeds where others do not."""
    result = shape
    for edge, radius in sorted(specs, key=lambda s: s[1]):
        result = result.makeFillet(radius, [edge])
    return result


#: Tried in this order. Cheapest and most likely first.
ORDER = (
    all_at_once,
    by_tangency_chain,
    largest_first,
    defer_equal_adjacent,
    smallest_first,
)


def solve(shape, specs, strategies=ORDER, preflight=True):
    """Search for a blend that actually validates.

    Returns ``(shape_or_None, attempts)``. ``attempts`` is the full record, which
    is what lets the UI say *why* a blend failed instead of just that it did.
    """
    attempts = []

    warnings = []
    if preflight:
        refusals, warnings = feasibility.check(shape, specs)
        if refusals:
            verdict = validation.Verdict(
                False, [r["reason"] for r in refusals], {"problems": refusals}
            )
            return None, [Attempt("preflight", verdict=verdict)]

    for strategy in strategies:
        try:
            candidate = strategy(shape, specs)
        except Exception as exc:
            attempts.append(Attempt(strategy.__name__, error=str(exc)))
            continue

        if candidate is None:
            attempts.append(Attempt(strategy.__name__, error="not applicable"))
            continue

        verdict = validation.validate(candidate, source=shape)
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
    if head.name == "preflight":
        return "Refused before building: " + "; ".join(head.verdict.reasons)

    lines = ["Tried %d strategies, none produced a valid solid:" % len(attempts)]
    for attempt in attempts:
        if attempt.error:
            detail = attempt.error
        elif attempt.verdict:
            detail = "; ".join(attempt.verdict.reasons)
        else:
            detail = "no result"
        lines.append("  - %s: %s" % (attempt.name, detail))
    return "\n".join(lines)

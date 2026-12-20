# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Honest validation of a blend result.

OCCT's success flag cannot be trusted. Upstream has cases where ``IsDone()``
reports success and ``BRepCheck_Analyzer`` agrees, while the shape is in fact
self-interfering, and cases where an oversized radius yields an invalid solid
with no error at all. See OCCT #1769 and #1701.

So every result passes through here before it is allowed into a document.
"""
from freecad.blend import geometry

#: How far past the estimated change in volume a result may go before it is
#: rejected. The estimate is crude, so this is generous: it is there to catch a
#: result that is wrong by a lot, not to second-guess a good one.
VOLUME_SLACK = 2.0


class Verdict:
    """The outcome of validating one candidate shape."""

    def __init__(self, ok, reasons=None, metrics=None):
        self.ok = ok
        self.reasons = reasons or []
        self.metrics = metrics or {}

    def __bool__(self):
        return self.ok

    def __repr__(self):
        if self.ok:
            return "<Verdict ok %s>" % (self.metrics,)
        return "<Verdict REJECTED %s>" % ("; ".join(self.reasons),)


def volume_budget(source, specs):
    """The most a set of fillets or chamfers could plausibly change a solid's volume.

    Each edge sweeps the cross-section a fillet rounds off its wedge along its
    length (a chamfer, the triangle it cuts); each end may add a corner patch.
    Convex edges remove that much, concave ones add it, so this bounds the
    size of the change, not its sign.
    """
    import math

    total = 0.0
    for spec in specs:
        edge = spec[0]
        size = geometry.largest(spec)
        angle = geometry.wedge_angle(source, edge)
        if geometry.is_chamfer(spec):
            # Unknown: a right angle, where the triangle is largest.
            chamfer = spec[1]
            first = chamfer.law.largest if chamfer.law else chamfer.distance
            section = geometry.chamfer_area(first, math.pi / 2 if angle is None else angle,
                                            first * chamfer.ratio)
        else:
            # Unknown: assume a sharp wedge, which is generous.
            section = geometry.wedge_area(size, 0.5 if angle is None else angle)
        total += section * (edge.Length + 2 * size)
        total += size ** 3
    return total


def _kind(specs):
    chamfers = [geometry.is_chamfer(spec) for spec in specs]
    if all(chamfers):
        return "chamfers"
    return "fillets and chamfers" if any(chamfers) else "fillets"


def validate(result, source=None, expect_solid=True, specs=None):
    """Check a blend result thoroughly enough to trust it.

    ``source`` is the shape the blend was applied to, used for sanity checks that
    need a before-and-after comparison; ``specs``, when given, sizes how much
    the volume may change.
    """
    reasons = []
    metrics = {}

    if result is None:
        return Verdict(False, ["builder returned nothing"])

    if result.isNull():
        return Verdict(False, ["result is a null shape"])

    # 1. The basic check, which stock FreeCAD already skips on the fillet path.
    if not result.isValid():
        reasons.append("BRepCheck reports the shape is invalid")

    # 2. Topology: a filleted solid should still be exactly one solid.
    solids = len(result.Solids)
    metrics["solids"] = solids
    if expect_solid:
        if solids == 0:
            reasons.append("result contains no solid")
        elif solids > 1:
            reasons.append(
                "result fragmented into %d solids; a blend must not split the part"
                % solids
            )

    # 3. Volume sanity. A fillet changes the volume by about its cross-section
    #    times its length: removing it on a convex edge, adding it on a concave
    #    one. A result far outside that is wrong whatever BRepCheck says.
    try:
        volume = result.Volume
        metrics["volume"] = volume
        if volume <= 0:
            reasons.append("result has non-positive volume")
        elif source is not None:
            before = source.Volume
            metrics["volume_before"] = before
            if before > 0:
                metrics["volume_ratio"] = volume / before
            if specs:
                budget = volume_budget(source, specs)
                change = abs(volume - before)
                metrics["volume_change"] = change
                metrics["volume_budget"] = budget
                if change > budget * VOLUME_SLACK + 1e-9:
                    reasons.append(
                        "volume changed by %.4g, far more than %s of these "
                        "sizes can (about %.4g at most)" % (change, _kind(specs), budget)
                    )
            elif before > 0 and volume / before < 0.5:
                reasons.append(
                    "fillet removed over half the part (volume ratio %.4f); "
                    "the radius is almost certainly too large" % (volume / before)
                )
    except Exception as exc:
        geometry.reraise_fault(exc)
        reasons.append("volume could not be computed: %s" % exc)

    # 4. Deep check. Reports per-subshape faults that isValid() summarises away.
    try:
        result.check(True)
    except Exception as exc:
        geometry.reraise_fault(exc)
        reasons.append("deep check failed: %s" % exc)

    # 5. Degenerate faces are a common signature of a blend that "worked".
    #    "Tiny" is relative to the radii asked for: a 1e-5 mm fillet makes
    #    honest faces far smaller than any fixed threshold.
    floor = 1e-7
    if specs:
        floor = min(floor, 1e-4 * min(geometry.smallest(s) for s in specs) ** 2)
    try:
        tiny = [f for f in result.Faces if f.Area < floor]
        metrics["degenerate_faces"] = len(tiny)
        if tiny:
            reasons.append("%d degenerate faces in result" % len(tiny))
    except Exception as exc:
        geometry.reraise_fault(exc)

    return Verdict(not reasons, reasons, metrics)

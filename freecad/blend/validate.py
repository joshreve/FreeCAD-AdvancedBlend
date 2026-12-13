"""Honest validation of a blend result.

OCCT's success flag cannot be trusted. Upstream has cases where ``IsDone()``
reports success and ``BRepCheck_Analyzer`` agrees, while the shape is in fact
self-interfering, and cases where an oversized radius yields an invalid solid
with no error at all. See OCCT #1769 and #1701.

So every result passes through here before it is allowed into a document.
"""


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


def validate(result, source=None, expect_solid=True):
    """Check a blend result thoroughly enough to trust it.

    ``source`` is the shape the blend was applied to, used for sanity checks that
    need a before-and-after comparison.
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

    # 3. Volume sanity. A fillet removes a little material, never most of it,
    #    and never adds any.
    try:
        volume = result.Volume
        metrics["volume"] = volume
        if volume <= 0:
            reasons.append("result has non-positive volume")
        elif source is not None:
            before = source.Volume
            metrics["volume_before"] = before
            if before > 0:
                ratio = volume / before
                metrics["volume_ratio"] = ratio
                if ratio > 1.001:
                    reasons.append(
                        "fillet added material (volume ratio %.4f)" % ratio
                    )
                elif ratio < 0.5:
                    reasons.append(
                        "fillet removed over half the part (volume ratio %.4f); "
                        "the radius is almost certainly too large" % ratio
                    )
    except Exception as exc:
        reasons.append("volume could not be computed: %s" % exc)

    # 4. Deep check. Reports per-subshape faults that isValid() summarises away.
    try:
        result.check(True)
    except Exception as exc:
        reasons.append("deep check failed: %s" % exc)

    # 5. Degenerate faces are a common signature of a blend that "worked".
    try:
        tiny = [f for f in result.Faces if f.Area < 1e-7]
        metrics["degenerate_faces"] = len(tiny)
        if tiny:
            reasons.append("%d degenerate faces in result" % len(tiny))
    except Exception:
        pass

    return Verdict(not reasons, reasons, metrics)

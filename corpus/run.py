"""Score the corpus against stock FreeCAD and against the solver.

    python -I corpus/run.py

The number that matters is not how many cases build, but how many build
*correctly* - and, crucially, how many bad results are caught rather than
silently returned.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _stock(shape, specs):
    """What plain FreeCAD does today, trusting the result as stock code does."""
    try:
        uniform = {radius for _, radius in specs}
        if len(uniform) == 1:
            result = shape.makeFillet(uniform.pop(), [edge for edge, _ in specs])
        else:
            result = shape
            for edge, radius in specs:
                result = result.makeFillet(radius, [edge])
        return ("built", result)
    except Exception as exc:
        return ("raised", str(exc))


def main():
    import FreeCAD  # noqa: F401  (needed before Part)
    from corpus import cases
    from freecad.blend import strategies
    from freecad.blend import validate as validation

    rows = []
    for name in cases.names():
        shape, specs, _note = cases.build(name)

        outcome, payload = _stock(shape, specs)
        if outcome == "raised":
            stock = "raised"
        else:
            stock = "valid" if validation.validate(payload, shape) else "SILENTLY-INVALID"

        result, attempts = strategies.solve(shape, specs)
        if result is not None:
            ours = "valid (%s)" % attempts[-1].name
        elif attempts and attempts[0].name == "preflight":
            ours = "refused up front"
        else:
            ours = "refused after %d tries" % len(attempts)

        rows.append((name, stock, ours))

    width = max(len(r[0]) for r in rows)
    print()
    print("%-*s  %-18s  %s" % (width, "case", "stock FreeCAD", "freecad-blend"))
    print("%-*s  %-18s  %s" % (width, "-" * width, "-" * 18, "-" * 26))
    for name, stock, ours in rows:
        print("%-*s  %-18s  %s" % (width, name, stock, ours))

    silent = sum(1 for _, stock, _ in rows if stock == "SILENTLY-INVALID")
    caught = sum(
        1 for _, stock, ours in rows
        if stock == "SILENTLY-INVALID" and ours.startswith("refused")
    )
    print()
    print("silently invalid under stock : %d / %d" % (silent, len(rows)))
    print("of those, caught by this tool: %d / %d" % (caught, silent))
    return 0


if __name__ == "__main__":
    sys.exit(main())

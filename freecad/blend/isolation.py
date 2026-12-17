"""Crash isolation: run risky blend attempts in a separate FreeCAD process.

An oversized fillet can be an access violation inside OCCT (#1808, #1822), and
that takes the whole application down with the user's unsaved work. So a risky
request is solved in a worker: a headless FreeCAD interpreter that receives the
shape as a BREP file and the edges as indices, and sends back a BREP.

The worker announces each strategy before trying it. If it dies, the parent
knows exactly which strategy killed it, records that, and starts a fresh worker
on the strategies that remain. Whatever comes back is validated again here:
never trust the success flag, not even our own worker's.

BREP carries no element names, so a result from a worker is geometry only. That
is fine for a recorded blend; a native ``Part::Fillet`` recomputes in place.
"""
import json
import os
import subprocess
import sys
import tempfile

from freecad.blend import geometry
from freecad.blend import validate as validation

#: Seconds one worker may spend before it is killed and its strategy failed.
TIMEOUT = 120

#: Radius as a fraction of pre-flight's limit above which "auto" isolates.
RISKY = 0.8

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: The ``Isolate`` preference.
AUTO, ALWAYS, NEVER = 0, 1, 2

CRASHED = "crashed the geometry kernel (in a separate process: nothing was lost)"


def is_risky(shape, specs):
    """True when any radius comes close to what pre-flight would allow."""
    from freecad.blend import feasibility

    others = [spec[0] for spec in specs]
    for spec in specs:
        limit = feasibility.max_radius(shape, spec[0], others)
        if limit and geometry.largest(spec) > RISKY * limit:
            return True
    return False


def choose(shape, specs, mode=AUTO):
    """Solve in a worker or in this process, as ``mode`` says.

    ``AUTO`` pays a worker's start-up (a second or two) only for requests near
    the limit, which is where the crashes are.
    """
    from freecad.blend import strategies

    if mode == ALWAYS or (mode == AUTO and is_risky(shape, specs)):
        return solve(shape, specs)
    return strategies.solve(shape, specs)


def python_executable():
    """An interpreter that can ``import FreeCAD``.

    In the GUI ``sys.executable`` is FreeCAD itself, which cannot run a script
    headless, so look for the Python it ships beside it.
    """
    name = os.path.basename(sys.executable).lower()
    if name.startswith("python"):
        return sys.executable
    import FreeCAD

    folders = [os.path.dirname(sys.executable), os.path.join(FreeCAD.getHomePath(), "bin")]
    for folder in folders:
        for candidate in ("python.exe", "python3", "python"):
            path = os.path.join(folder, candidate)
            if os.path.isfile(path):
                return path
    raise RuntimeError("no Python interpreter found beside FreeCAD")


def _freecad_paths():
    import FreeCAD

    home = FreeCAD.getHomePath()
    return [p for p in (os.path.join(home, "bin"), os.path.join(home, "lib")) if os.path.isdir(p)]


def _strategy_name(strategy):
    if isinstance(strategy, str):
        return strategy
    module = strategy.__module__
    if module == "freecad.blend.strategies":
        return strategy.__name__
    return "%s:%s" % (module, strategy.__name__)


def _label(name):
    return name.rsplit(":", 1)[-1]


def solve(shape, specs, strategies=None, preflight=True, timeout=TIMEOUT, extra_paths=()):
    """Like ``strategies.solve``, but every OCCT build happens in a worker.

    Returns ``(shape_or_None, attempts)``.
    """
    from freecad.blend import feasibility
    from freecad.blend import strategies as solver

    strategies = solver.ORDER if strategies is None else strategies
    warnings = []
    attempts = []
    if preflight:
        refusals, warnings = feasibility.check(shape, specs)
        if refusals:
            # As in strategies.solve: OCCT is not asked, the bridges may be.
            verdict = validation.Verdict(
                False, [r["reason"] for r in refusals], {"problems": refusals})
            attempts.append(solver.Attempt("preflight", verdict=verdict))
            strategies = [s for s in strategies if solver.is_bridge(s)]
            warnings = []
            if not strategies:
                return None, attempts

    indices = [_index(shape, spec[0]) for spec in specs]
    radii = [list(geometry.radii(spec)) for spec in specs]
    laws = [[spec[1].points, spec[1].section] if geometry.is_law(spec) else None
            for spec in specs]
    remaining = [_strategy_name(s) for s in strategies]

    with tempfile.TemporaryDirectory(prefix="blend-") as folder:
        source = os.path.join(folder, "source.brep")
        shape.exportBrep(source)
        while remaining:
            result_path = os.path.join(folder, "result-%d.brep" % len(attempts))
            job = {
                "source": source, "result": result_path, "edges": indices,
                "radii": radii, "laws": laws, "strategies": remaining,
            }
            paths = [_ROOT, *extra_paths, *_freecad_paths()]
            winner, crashed_on = _run_worker(job, paths, timeout, attempts)
            if winner is not None:
                import Part

                candidate = Part.Shape()
                candidate.importBrep(result_path)
                verdict = validation.validate(candidate, source=shape, specs=specs)
                if warnings:
                    verdict.metrics["warnings"] = warnings
                attempts[-1] = solver.Attempt(_label(winner), candidate, verdict)
                if verdict:
                    return candidate, attempts
                # The worker accepted something we do not: carry on after it.
                crashed_on = winner
            if crashed_on is None:
                break
            remaining = remaining[remaining.index(crashed_on) + 1:]
    return None, attempts


def _index(shape, edge):
    for index, candidate in enumerate(shape.Edges):
        if candidate.isSame(edge):
            return index
    raise ValueError("edge does not belong to the shape")


def _run_worker(job, paths, timeout, attempts):
    """Run one worker over ``job["strategies"]``.

    Appends an Attempt per strategy it reports. Returns ``(winner, stopped_on)``:
    ``winner`` names the strategy whose result was written, ``stopped_on`` the
    strategy that was running when the worker died.
    """
    from freecad.blend import strategies as solver

    worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_worker.py")
    stderr = ""
    try:
        proc = subprocess.run(
            [python_executable(), "-I", worker, *paths],
            input=json.dumps(job), capture_output=True, text=True,
            timeout=timeout, cwd=_ROOT,
        )
        output, ended, stderr = proc.stdout, proc.returncode, proc.stderr
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        ended = "timeout"

    running = None
    for line in output.splitlines():
        kind, _, rest = line.partition(" ")
        if kind == "START":
            running = rest
        elif kind == "FAIL":
            name, _, detail = rest.partition(" ")
            attempts.append(solver.Attempt(_label(name), error=detail or "failed"))
            running = None
        elif kind == "WIN":
            attempts.append(solver.Attempt(_label(rest)))
            return rest, None
    if running is not None:
        error = "timed out after %d s" % timeout if ended == "timeout" else CRASHED
        attempts.append(solver.Attempt(_label(running), error=error))
        return None, running
    if ended != 0:
        attempts.append(solver.Attempt("worker", error="the worker failed: " + _tail(stderr)))
    return None, None


def _tail(text):
    lines = [line for line in (text or "").strip().splitlines() if line.strip()]
    return lines[-1] if lines else "no output"

# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Shreve
"""Crash isolation: run risky blend attempts in a separate FreeCAD process.

An oversized fillet can be an access violation inside OCCT (#1808, #1822), and
that takes the whole application down with the user's unsaved work. So a risky
request is solved in a worker: a headless FreeCAD interpreter that receives the
shape as a BREP file and the edges as indices, and sends back a BREP.

The worker announces each strategy before trying it. If it dies, the parent
knows exactly which strategy killed it, records that, and starts a fresh worker
on the strategies that remain. Whatever comes back is validated again here:
never trust the success flag, not even our own worker's.

The worker is kept between requests (one per session, started on first use),
so only the first pays FreeCAD's start-up; one that dies is replaced on the
next request. Suggestions (``bridge.suggest``) run there too.

BREP carries no element names, so a result from a worker is geometry only. That
is fine for a recorded blend; a native ``Part::Fillet`` recomputes in place.
"""
import atexit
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

#: Said once, the first time a fault moves the session to the worker.
STICKY = ("Blend: the geometry kernel faulted in FreeCAD's own process. FreeCAD "
          "caught it, but from now on this session solves every blend in a "
          "separate process (save your work; restarting FreeCAD clears this).")

_said = False


def is_risky(shape, specs):
    """True when any radius comes close to what pre-flight would allow."""
    from freecad.blend import feasibility

    others = [spec[0] for spec in specs]
    for spec in specs:
        chamfer = geometry.is_chamfer(spec) and geometry.chamfer_faces(shape, spec[0], spec[1])
        limit = feasibility.max_radius(shape, spec[0], others, chamfer)
        if limit and geometry.largest(spec) > RISKY * limit:
            return True
    return False


def choose(shape, specs, mode=AUTO):
    """Solve in a worker or in this process, as ``mode`` says.

    ``AUTO`` pays a worker's start-up (a second or two) only for requests near
    the limit, which is where the crashes are, or for every request once OCCT
    has faulted in this process: it survived, but it ran the faulting call.
    """
    from freecad.blend import strategies

    if mode == ALWAYS or (mode == AUTO and (strategies.faulted_in_session()
                                            or is_risky(shape, specs))):
        return solve(shape, specs)
    result, attempts = strategies.solve(shape, specs, strategies=strategies.ORDER)
    if mode == AUTO and strategies.faulted(attempts):
        _say_once()
        # OCCT faulted here and FreeCAD caught it: carry on where it cannot
        # do harm, with the strategies not yet tried.
        done = {a.name for a in attempts}
        rest = [s for s in strategies.ORDER if s.__name__ not in done]
        if attempts[0].name == "preflight":
            rest = [s for s in rest if strategies.is_bridge(s)]
        if rest:
            result, more = solve(shape, specs, strategies=rest, preflight=False)
            attempts += more
    return result, attempts


def _say_once():
    global _said
    if _said:
        return
    _said = True
    try:
        import FreeCAD
    except ImportError:
        return
    FreeCAD.Console.PrintWarning(STICKY + "\n")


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
    from freecad.blend import _worker, feasibility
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

    edges, radii, laws = _worker.encode_specs(shape, specs)
    remaining = [_strategy_name(s) for s in strategies]

    with tempfile.TemporaryDirectory(prefix="blend-") as folder:
        source = os.path.join(folder, "source.brep")
        shape.exportBrep(source)
        while remaining:
            result_path = os.path.join(folder, "result-%d.brep" % len(attempts))
            job = {
                "kind": "solve", "source": source, "result": result_path,
                "edges": edges, "radii": radii, "laws": laws, "strategies": remaining,
            }
            winner, crashed_on = _run_worker(job, extra_paths, timeout, attempts)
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


def suggest(shape, specs, names=None, timeout=TIMEOUT, extra_paths=()):
    """``bridge.suggest`` in a worker: the candidates are OCCT builds too.

    Returns the validated suggestions; none if the worker died or timed out.
    """
    return suggest_later(shape, specs, names, timeout, extra_paths).result()


def suggest_later(shape, specs, names=None, timeout=TIMEOUT, extra_paths=()):
    """Start :func:`suggest` and return at once: a :class:`Pending` to poll,
    so the panel can show why a blend failed while the worker looks for
    alternatives."""
    import shutil

    from freecad.blend import _worker

    edges, radii, laws = _worker.encode_specs(shape, specs)
    folder = tempfile.mkdtemp(prefix="blend-")
    source = os.path.join(folder, "source.brep")
    try:
        shape.exportBrep(source)
        job = {"kind": "suggest", "source": source, "edges": edges, "radii": radii,
               "laws": laws, "names": names}
        handle = _worker_for(extra_paths).submit(job, timeout)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return Pending(handle, shape, folder)


class Pending:
    """Suggestions on their way from the worker."""

    def __init__(self, job, shape, folder):
        self.job = job
        self.shape = shape
        self.folder = folder
        self._offers = None

    def ready(self):
        return self._offers is not None or self.job.poll()

    def result(self):
        """The suggestions, waiting for them if they are not in yet."""
        if self._offers is None:
            lines, _ = self.job.wait()
            try:
                self._offers = self._read(lines)
            finally:
                import shutil
                shutil.rmtree(self.folder, ignore_errors=True)
        return self._offers

    def _read(self, lines):
        import Part

        from freecad.blend import _worker
        from freecad.blend.bridge import Suggestion

        offers = []
        for line in lines:
            kind, _, rest = line.partition(" ")
            if kind != "SUGG":
                continue
            found = json.loads(rest)
            candidate = Part.Shape()
            candidate.importBrep(found["shape"])
            if not validation.validate(candidate, source=self.shape):
                continue
            specs = [] if found["edges"] is None else _worker.decode_specs(
                self.shape, found["edges"], found["radii"], found["laws"])
            offers.append(Suggestion(found["recipe"], found["text"], candidate, specs,
                                     found["covers"], found["key"]))
        return offers


class Worker:
    """One worker process, kept between jobs.

    Started on first use; a job that kills it or runs out of time leaves it
    dead, and the next job starts a fresh one.
    """

    def __init__(self, paths):
        self.paths = list(paths)
        self.proc = None
        self.lines = None
        self.current = None  # the Job in flight

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        import queue
        import threading

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_worker.py")
        self.proc = subprocess.Popen(
            [python_executable(), "-I", worker, *self.paths],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, cwd=_ROOT, creationflags=flags)
        self.lines = queue.Queue()
        self.errors = []

        def pump(stream, into, end):
            for line in stream:
                into(line.rstrip("\n"))
            end()

        out, err = self.lines.put, self._error
        threading.Thread(target=pump, args=(self.proc.stdout, out, lambda: out(None)),
                         daemon=True).start()
        threading.Thread(target=pump, args=(self.proc.stderr, err, lambda: None),
                         daemon=True).start()

    def _error(self, line):
        self.errors = (self.errors + [line])[-20:]

    def stop(self):
        self.current = None
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            self.proc = None

    def run(self, job, timeout):
        """Send ``job`` and wait for it; return ``(lines, ended)``.

        ``ended`` is ``"done"``, ``"timeout"`` (the worker was killed) or the
        exit code of a worker that died. ``lines`` are what it printed for this
        job, READY and DONE left out.
        """
        return self.submit(job, timeout).wait()

    def submit(self, job, timeout):
        """Send ``job`` without waiting: a :class:`Job` to poll or wait on.

        One job at a time: an earlier one still running is waited for first.
        """
        import time

        if self.current is not None:
            self.current.wait()
        if not self.alive:
            self.stop()
            self.start()
        try:
            self.proc.stdin.write(json.dumps(job) + "\n")
            self.proc.stdin.flush()
        except OSError:
            pass  # it died already: reading sees the end
        self.current = Job(self, time.monotonic() + timeout)
        return self.current


class Job:
    """One job sent to a :class:`Worker`, read as its lines arrive."""

    def __init__(self, worker, deadline):
        self.worker = worker
        self.deadline = deadline
        self.lines = []
        self.ended = None

    def poll(self):
        """Read what has arrived; True once the job is over."""
        import queue
        import time

        while self.ended is None:
            try:
                line = self.worker.lines.get_nowait()
            except queue.Empty:
                if time.monotonic() > self.deadline:
                    self._end("timeout")
                    self.worker.stop()
                break
            self._take(line)
        return self.ended is not None

    def wait(self):
        import queue
        import time

        while self.ended is None:
            try:
                line = self.worker.lines.get(
                    timeout=max(0.0, self.deadline - time.monotonic()))
            except queue.Empty:
                self._end("timeout")
                self.worker.stop()
                break
            self._take(line)
        return self.lines, self.ended

    def _take(self, line):
        if line is None:
            proc = self.worker.proc
            self._end(proc.wait() if proc is not None else -1)
            self.worker.proc = None
        elif line == "DONE":
            self._end("done")
        elif line != "READY":
            self.lines.append(line)

    def _end(self, how):
        self.ended = how
        if self.worker.current is self:
            self.worker.current = None


_WORKERS = {}


def _worker_for(extra_paths=()):
    """The session's warm worker for these import paths."""
    paths = (_ROOT, *extra_paths, *_freecad_paths())
    worker = _WORKERS.get(paths)
    if worker is None:
        worker = _WORKERS[paths] = Worker(paths)
    return worker


def shutdown():
    """Stop every warm worker (they also end when this process does)."""
    for worker in _WORKERS.values():
        worker.stop()
    _WORKERS.clear()


atexit.register(shutdown)


def _run_worker(job, extra_paths, timeout, attempts):
    """Run ``job["strategies"]`` in the warm worker.

    Appends an Attempt per strategy it reports. Returns ``(winner, stopped_on)``:
    ``winner`` names the strategy whose result was written, ``stopped_on`` the
    strategy that was running when the worker died.
    """
    from freecad.blend import strategies as solver

    worker = _worker_for(extra_paths)
    lines, ended = worker.run(job, timeout)
    running = None
    for line in lines:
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
        elif kind == "ERROR":
            attempts.append(solver.Attempt("worker", error="the worker failed: " + rest))
            return None, None
    if running is not None:
        error = "timed out after %d s" % timeout if ended == "timeout" else CRASHED
        attempts.append(solver.Attempt(_label(running), error=error))
        return None, running
    if ended != "done":
        attempts.append(solver.Attempt(
            "worker", error="the worker failed: " + _tail("\n".join(worker.errors))))
    return None, None


def _tail(text):
    lines = [line for line in (text or "").strip().splitlines() if line.strip()]
    return lines[-1] if lines else "no output"

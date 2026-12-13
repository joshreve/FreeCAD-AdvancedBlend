# Blend — advanced blend and fillet tools for FreeCAD

## Why

On FreeCAD 1.1.1, with no addon installed:

```python
b = Part.makeBox(10, 10, 10)
b.makeFillet(6.0, b.Edges).isValid()   # -> False
```

No exception. No warning. A silently invalid solid, handed straight back. This is
the same class of failure as [OCCT #1769](https://github.com/Open-Cascade-SAS/OCCT/issues/1769),
and upstream the oversized case can crash outright
([#1808](https://github.com/Open-Cascade-SAS/OCCT/issues/1808),
[#1822](https://github.com/Open-Cascade-SAS/OCCT/issues/1822)).

So the first job here is not exotic geometry. It is honesty.

## What it does

- **Pre-flight.** Refuses a radius that cannot fit, before OCCT is asked — and
  tells you the largest radius the edge *can* take.
- **Real validation.** Checks validity, solid count, volume sanity and degenerate
  faces. Never trusts the success flag.
- **Strategy search.** A blend is an ordered search, not one call: all-at-once,
  then by tangency chain, largest-radius-first, deferring equal-radius
  adjacencies ([#1701](https://github.com/Open-Cascade-SAS/OCCT/issues/1701)),
  then smallest-first. First result that validates wins.
- **Useful failures.** Names the strategies tried and why each was rejected.
- **Native output.** A plain fillet is written as a real `Part::Fillet`, which is
  parametric and readable by stock FreeCAD.

## Benchmark

`corpus/` is the measurement, built before the tool so progress is a pass-rate
delta rather than a claim:

```bash
python -I corpus/run.py
```

Current result — 10 cases, including reproductions of real upstream failures:

```
silently invalid under stock : 1 / 10
of those, caught by this tool: 1 / 1
```

with no false refusals: every case stock builds correctly, this builds correctly too.

> The corpus earned its keep immediately. The first draft of the feasibility
> bound used the edge's own length and the part's bounding box, and refused three
> cases stock handles fine. A fillet expands *perpendicular* to its edge, so the
> adjacent edges are the constraint — a 2 mm fillet on the 1.5 mm-long corner edge
> of a thin plate is perfectly legitimate. The benchmark caught that on its first
> run.

## Roadmap

| Phase | Scope |
|---|---|
| B0 | Benchmark corpus ✔ |
| B1 | Pre-flight, validation, strategy solver, diagnostics, toponaming edge refs |
| B2 | Surface-built blends: face-to-face, corner patches, multi-point radius laws, G2 |
| B3 | *Optional*, upstream only — see `CONTEXT.md` §C++ |

Three OCCT parameters have no Python binding at any level: `SetRadius` with a
`Law_Function`, `SetFilletShape`, and `ChFi3d` corner control. If the corpus shows
they matter, the right vehicle is a focused FreeCAD core PR, **not** a separate
compiled module. Reasoning is in `CONTEXT.md`.

## Development

```bash
python -m venv --system-site-packages .venv   # from FreeCAD's own interpreter
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest tests -q
```

## License

LGPL-2.1-or-later, matching FreeCAD.

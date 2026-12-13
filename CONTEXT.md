# CONTEXT — freecad-blend

Reload context for this repo. Everything here was **verified against an installed
FreeCAD**, not assumed. Shared plan: `../workspaces/freecad-mods-PLAN.md`.

## Why this exists

On FreeCAD 1.1.1 and 26.3 (OCCT 8.0.2), with nothing installed:

```python
b = Part.makeBox(10, 10, 10)
b.makeFillet(6.0, b.Edges).isValid()   # -> False, and nothing is raised
```

A silently invalid solid, handed straight back. So the first job is **not** exotic
geometry — it is honesty. Capability comes second.

## Verified facts — do not re-derive

| Finding | Result |
|---|---|
| `Shape.makeFillet` signatures | `(r, edges)` and `(r1, r2, edges)` only |
| Per-edge radii | **`Part::Fillet.Edges = [(i, r1, r2), …]` works** — more Python reach than `makeFillet` suggests |
| Oversized radius | Returns invalid shape, raises nothing |
| Toponaming surface | `getElementMappedName`, `getElementHistory`, `mapSubElement`, `ElementMap` present |
| `Surface::Blend` | Does not exist. `Surface::Filling`, `GeomFillSurface`, `Sections` do |

### Upstream failure modes designed against

| Failure | Source | Mitigation here |
|---|---|---|
| `IsDone()` true, shape invalid | [OCCT #1769](https://github.com/Open-Cascade-SAS/OCCT/issues/1769) | `validate.py` — never trust the flag |
| Oversized radius crashes | [#1808](https://github.com/Open-Cascade-SAS/OCCT/issues/1808), [#1822](https://github.com/Open-Cascade-SAS/OCCT/issues/1822) | `feasibility.py` pre-flight |
| Rebuilding a failed maker crashes | [FreeCAD PR #278](https://github.com/sean-de-courcy/FreeCAD/pull/278) | Fresh maker per attempt; never retry a failed shape object |
| Equal-radius adjacency blows up vertex tolerance | [#1701](https://github.com/Open-Cascade-SAS/OCCT/issues/1701) | `defer_equal_adjacent` strategy |
| `UnifySameDomain` breaks fillets on fused shapes | [Abundance #1934](https://github.com/BarbourSmith/Abundance/issues/1934) | `l-bracket-inner-corner` corpus case |

## Layout

```
freecad/blend/
  feasibility.py  Pre-flight. Two-tier: REFUSE (crash-likely) vs WARN (attempt anyway).
  validate.py     Honest validation: validity, solid count, volume sanity,
                  degenerate faces. Gates every candidate.
  strategies.py   The solver. Plain functions (shape, specs) -> Shape | None,
                  tried in order; first that VALIDATES wins.
  feature.py      Writes results back. Prefers native Part::Fillet.
corpus/           B0 benchmark. Built BEFORE the tool, on purpose.
```

## The geometric error worth remembering

The first draft of `max_radius` bounded by the **edge's own length** and the
part's bounding box. That refused three cases stock FreeCAD builds correctly, and
the corpus caught it on its first run.

**A fillet expands perpendicular to its edge.** The edge's own length is not the
constraint; the *adjacent* edges are. A 2 mm fillet on the 1.5 mm-long corner edge
of a 50×50×1.5 plate is legitimate — it runs along that edge and expands into the
50 mm plan directions.

This is the argument for B0 existing at all: it audits the tool's own judgment,
not just OCCT's.

## Current benchmark

```
silently invalid under stock : 1 / 10
of those, caught by this tool: 1 / 1
```

Zero false refusals: every case stock builds correctly, this builds correctly too.
Run with `python -I corpus/run.py`. CI publishes this per commit.

## On C++ — read before proposing it

The pre-flight, validation and strategy layers stay **Python permanently**.
Porting them buys nothing: they orchestrate OCCT `Build()` calls that are already
native, so Python overhead is noise against geometry cost.

Exactly three things have no Python binding at any level:

- `BRepFilletAPI_MakeFillet::SetRadius(Handle(Law_Function), …)` — multi-point radius laws
- `SetFilletShape(ChFi3d_Rational | QuasiAngular | Polynomial)` — conic / G2 cross-sections
- `ChFi3d` corner and setback control

**A standalone pybind11 module was considered and rejected:**

1. **ABI lock-in** — must match FreeCAD's exact OCCT build, MSVC runtime and
   Python ABI, across OCCT 7/8 and three releases a year.
2. **The handoff loses toponaming** — BREP is geometry-only, with no field for
   FreeCAD element names. Pointer-casting across modules is the ABI trap again.
3. **No delivery path** — the Addon Manager ships source via git, not wheels.

If the three gaps prove to matter, the correct vehicle is a **focused FreeCAD core
PR** on the existing `Part` bindings. Gate it on corpus evidence that B2's
surface-built path cannot serve the case acceptably.

## Rules

1. Never return an invalid shape to a document. Fail loudly with a reason.
2. Never trust OCCT's success flag.
3. Never reuse a maker after a failed build.
4. **No Qt from `execute()`.** On 26.3 a FeaturePython `execute()` always runs on
   the main thread, so this rule is defensive. Note the cost, though: one
   recorded-blend FeaturePython makes the user's *whole* document recompute
   synchronously. Prefer the native `Part::Fillet` path. See `docs/ENVIRONMENT.md`.
5. Pre-flight REFUSE is for crash-likely only. A false refusal is its own failure
   mode; let validation arbitrate everything else.

## Tests

`.venv-263/Scripts/python -m pytest tests -q` (26.3, primary) and
`.venv/Scripts/python -m pytest tests -q` (1.1.1) — **13 passing on both.**
`test_strategies.py::test_solver_never_returns_an_invalid_shape` sweeps the whole
corpus and is the invariant that matters most.

## Next

B1: toponaming-backed edge references (`getElementMappedName`), tangency-chain
selection UI, diagnostics panel, subprocess crash isolation. Grow the corpus with
real parts — ten cases is a start, not a benchmark.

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
  geometry.py     Shared helpers: spec radii, tangency, locating edges after a
                  pass, wedge angle and area.
  advanced.py     AdvancedBlend: FeaturePython that re-solves on recompute;
                  edges by PropertyLinkSub plus fingerprints for split edges.
  panel.py        The task panel: Qt-free Model + Report, thin TaskPanel.
  viewproviders.py  AdvancedBlend's icon, tree child, double-click to edit.
  surface.py      Surface-built blends (B2): radius laws and G2 sections from
                  lofted cross-sections; the surface_built strategy.
  isolation.py    Crash isolation: solve in a worker process (_worker.py) over
                  BREP; a crash fails one strategy and a fresh worker goes on.
  diagnosis.py    Why a blend does not fit: contact lines walked across each
                  face, fit radius per station, overflow class D1-D6.
  bridge.py       Bridges: exact recipes as strategies (bridge_r1 suppress/
                  restore, bridge_r2 extend/trim, bridge_r3 cliff) and
                  approximate suggestions (full round, fit radius, sliver,
                  partial), never built without the person's Apply.
  corner.py       Corner patches where surface-built blends meet at a vertex.
  face_blend.py   Face-to-face blends: a ball between two faces sharing no edge.
  face_panel.py   Its task panel: Qt-free FaceModel, thin FacePanel.
corpus/           B0 benchmark. Built BEFORE the tool, on purpose.
  cases.py        The cases: builder, edge selector, radius (or per-edge function).
  oracle.py       Independent judge of a result. Not validate.py.
  worker.py       Scores one case, stock or ours, in its own process.
  run.py          Runs every worker, tabulates, --write records RESULTS.md.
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

## Current benchmark (B0)

`python -I corpus/run.py` (add `--write` to update `corpus/RESULTS.md`). 54 cases,
each scored **twice, each in its own process**: stock, as a `Part::Fillet` feature
(what a user gets, one maker, per-edge radii), and the solver. A crash costs one
worker and is recorded as CRASH. Both columns are judged by `corpus/oracle.py`
(BRepCheck, one solid, positive volume, BOP check), **never by `validate.py`**: a
benchmark that scores the tool with its own judgement audits nothing. About 30 s.

B0 baseline, identical on 26.3 (OCCT 8.0.2) and 1.1.1 (OCCT 7.8.1):

| | |
|---|---|
| stock silently invalid | 8 / 54 |
| stock failed loudly | 7 |
| stock crashed | 0 |
| bad stock results caught | 8 / 8 |
| false refusals | **14** |
| returned invalid | 0 |

So at B0 the tool was honest but timid. **B1 brought the false refusals to 0**
(still 8/8 caught, 0 returned invalid, on both builds). The causes:

- **Chaining `makeFillet` on its own result can never work for mixed radii**: the
  edges passed in belong to the original, so the second call raises "edge does not
  belong to the shape". Every non-uniform path in the solver failed this way.
  `Part::Fillet` builds per-edge radii in one maker.
- **Concave fillets add material.** `validate.py` rejected any volume increase.
  Fixed by a volume *budget*: each edge's wedge cross-section times its length
  (`geometry.wedge_area`), bounding the size of the change, not its sign.
- **`max_radius` counted the wrong neighbours**: degenerate edges (a cone's apex:
  limit 0), the next arc of a tangent chain, and curved neighbours. And it halved
  every neighbour, though one whose far end gets no fillet allows its full length.
- **Tangents on periodic curves**: `Curve.parameter(point)` answers 0 for an arc
  ending at 2*pi, the far end. Pick the end by position (`geometry._tangent_at`).

Sequential strategies re-find their edges after each pass (`geometry.locate`:
result edges lying on the original curve). **OCCT propagates a fillet along a
tangent chain**: round one corner edge of a box and the other two join a smooth
chain with it, so the next pass fillets both at its radius. The third edge is
then gone, and the solver raises `EdgeLost` rather than accept the wrong radius.
Mixed radii and `(edge, r1, r2)` tapers build in one maker through `Part::Fillet`
in a hidden temp document (`newDocument(hidden=True, temp=True)`, ~3 ms).

### Corpus facts — do not re-derive

| Finding | Result |
|---|---|
| `Part::Fillet` and `PartDesign::Fillet` on box r=6 | Both report **Up-to-date** with an invalid shape in the document |
| 9 mm fillet through a 1 mm wall (`shell-outer-through-wall`) | `isValid()` **True**, 60% of the volume gone; only `check(True)` (BOP) reports `SelfIntersect` |
| OCCT #1769 sewn half-cylinders, tilt -0.0002 | Reproduces in Python on both builds: invalid, volume ratio 0.62 |
| OCCT #1808 / #1822, the reporters' BREPs (`corpus/upstream/`) | #1822 (4 edges at 35) is an **access violation** on 26.3 and 1.1.1; #1808 (all edges at 1) is one on 1.1.1 and fails loudly on 26.3. Rebuilt from the issue text they only fail loudly |
| Access violations on Windows | FreeCAD turns them into an exception (`"Access violation"`; `Part::Fillet` says "A fatal error occurred when making fillets") and the process lives on, untrustworthy. The corpus scores that as CRASH. `geometry.KernelFault`: never swallowed; in-process the solver stops (`strategies.FAULTED`) and `isolation.choose` sends the rest to a worker, which exits on one so a fresh worker goes on |
| OCCT #1701 (equal radius to an adjacent fillet), gist BREP | At 1.3, stock is Up-to-date and `isValid()`, but BOP finds SelfIntersect: silently invalid on both builds (PR #1753 is not in them). `surface_built` builds it. 1.35 is fine |
| Script gotcha | Import `json` *after* `FreeCAD`, which resets modules imported earlier |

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
`.venv/Scripts/python -m pytest tests -q` (1.1.1): 137 on 26.3 (2026-12-17),
some skipped on 1.1 (no element names on sub-shapes).
`test_strategies.py::test_solver_never_returns_an_invalid_shape` sweeps the whole
corpus and is the invariant that matters most.

## Crash isolation

`isolation.solve` runs the strategies in `_worker.py`, a headless interpreter fed
a BREP file and edge indices. The worker prints `START <strategy>` before each
attempt, so when it dies the parent knows which strategy did it, records
"crashed the geometry kernel", and starts a fresh worker on the rest. The
parent validates whatever comes back. `choose(..., mode)` follows the `Isolate`
preference (0 auto, 1 always, 2 never); auto isolates only requests above 80% of
pre-flight's limit.

The worker is warm: `isolation.Worker` keeps one process per session (per set
of import paths), fed one JSON job per line, each answered and ended by `DONE`.
A crash or timeout leaves it dead and the next job starts another. Jobs are
`solve` and `suggest` (`isolation.suggest`: `bridge.suggest` over there,
suggestions back as BREPs plus JSON, validated again here). The panel uses
`isolation.suggest` unless isolation is off. Measured in the 26.3 GUI
(`warm_probe.FCMacro`): first isolated blend 3.2 s, later ones 0.18 s; no worker
outlives FreeCAD (its stdin closes). `Model.check` caches its last report by
request, so OK straight after Check does not solve again.

Suggestions do not hold up a failed Check: `isolation.suggest_later` sends the
job and returns a `Pending`; the report says "Looking for something that would
work instead..." and the panel polls it from a `QTimer` (150 ms), filling the
list when the worker answers. Only the reader thread touches the pipe; BREPs
are imported and validated on the GUI thread. A worker takes one job at a time
(`Worker.submit` waits out the one in flight). Probed on `rib-top-2mm`: the
reason after 0.78 s, the suggestions 1.35 s later.

After a kernel fault in FreeCAD's own process (caught: Windows turns the
access violation into an exception), **auto mode isolates every later
request of the session** (`strategies.faulted_in_session()`), and says so
once in the Report view (`isolation.STICKY`). "Never" stays in-process. Not
covered: an AdvancedBlend's recompute still solves in-process (a worker's
BREP would lose its element names).

- In the GUI `sys.executable` is `FreeCAD.exe`; `python_executable()` finds the
  `python.exe` beside it (checked from `FreeCADCmd.exe`).
- `-I` drops the script's folder from `sys.path`, so the worker is given its
  paths as arguments, and imports only `sys`/`os` before FreeCAD.
- Test crashes use `faulthandler._sigsegv()`. On Windows `ctypes.string_at(0)`
  is caught as an `OSError` and the process lives.

## AdvancedBlend and toponaming (measured on 26.3)

| Upstream change | `PropertyLinkSub` / `Part::Fillet.EdgeLinks` | `Part::Fillet` | AdvancedBlend |
|---|---|---|---|
| Edge renumbered (Edge7 -> Edge10) | follows it | follows it | follows it |
| Edge split in two by a cut | marks it missing: `?Edge7` | **errors, keeps showing the stale shape**; its index now names another edge | finds both pieces from its fingerprint, blends them, says so in `Diagnostics` |

Fingerprint: five points along each edge (`Fingerprints`, hidden). A lost edge is
re-found as the edges lying on a B-spline through them (`geometry.locate`). A
recovered edge keeps its old fingerprint; its pieces need not touch.
Editing (`panel.model_for`) lists a recovered edge as its pieces, under their
current names, and OK writes those back (`Model.write_to`), so the link heals
instead of dropping the edge (probed: `?Edge7` -> Edge6, Edge10).

`execute()` tries last time's winning `Strategy` first, raises with
`strategies.explain` on failure (so the object shows the error), and writes
`Diagnostics` either way. It runs in-process: a worker per recompute would cost
seconds.

The Blend command opens the task panel (`panel.py`): radius for all, per-row
radius and end radius (a taper), pre-flight's "Up to" (red when exceeded), Add
selected, **Whole smooth run** (`geometry.tangent_chain`), Remove, Check. Check
and OK run the solver (isolated when risky); a failure keeps the panel open and
selects the offending edges. Result: native `Part::Fillet` when `all_at_once`
won (preference `PreferNative`, default on), else an AdvancedBlend. Probed in the
26.3 GUI (`blend_probe.FCMacro`): panel, too-big report and highlight, taper,
undo entry, edit by double-click with base/blend visibility swapped and
restored, smooth-run selection (8 edges), isolation from the GUI.

The first isolated solve of a session pays the worker's start-up (about 3 s
from the GUI); later ones reuse it.

## Surface-built blends (B2)

A spec may be `(edge, Law)`: `geometry.Law(points, section)` is a radius through
any number of `(t, r)` points (monotone cubic, no overshoot) with a `circular`
or `g2` cross-section. OCCT's strategies skip laws (`strategies.applicable`);
`surface.surface_built`, last in `ORDER`, builds them.

Construction: at stations along the edge, a closed profile across it (edge
point, the two tangent points, the blend curve between) is lofted into the
*corner wedge*, which is cut away (convex) or fused on (concave), then
`removeSplitter`. G2: a quintic Bezier with three poles on each face's line,
so curvature is 0 where it meets each face (tested with `curvatureAt`), set
back 1.25x a circular one. Circular + constant reproduces OCCT's fillet volume
to 1e-3 on box (convex), pocket floor and L-bracket (concave) and a 36-degree
star point.

Convex or concave: **not** by probing along the bisector, which is material
behind and air in front for both. Step out of one face and back past the
other: air for convex, material for concave.

Scope: straight edges between two planar faces (lofted); where they meet, a
corner patch (below) if every edge there is blended at one constant size.
Curved edges are swept (next section). Out of scope is quiet for ordinary
fillets and loud for laws ("needs ... (edge 1 runs between faces that curve
across it)"). Corpus: 7 beyond-stock cases built, 2 refused with their
reason (a law round a rim that does not close, laws meeting at a corner),
stock scored n/a.

AdvancedBlend has `Laws` (a "t:r, t:r" string per edge) and `Section`; the
panel has a Law column and a Cross-section choice. Probed in the GUI.

## Swept blends on curved edges (2026-12-17)

An edge that lies in a plane, between faces that run **straight across it**
(a cylinder's or cone's rim, a boss's root, an extruded outline's top), is
built by `BRepOffsetAPI_MakePipeShell`: the same profiles as the loft, swept
along the edge with the binormal held on the edge plane's normal. In that
frame a profile side lying on a face at every station stays on it in
between, so the wedge's strips coincide with the faces and the cut finds
them. "Straight across": the profile's two sides lie on the faces' surfaces
to `STRAIGHT_ACROSS` = 1e-7 at five stations (a sphere or a cylinder along
its length is not). Measured, 26.3:

- **Constant circular = OCCT's fillet volume to 1e-4** on a cylinder's rims,
  a boss root (concave) and a frustum. `boss-root-oversized` (6 on a boss 6
  from the plate's edge, stock silently invalid) now builds as asked.
- Sweep tolerance **1e-6**: at the default 1e-4 the strips stray 1e-5 off a
  cylinder and the cut silently does nothing; at 1e-7 a law failed to build.
- **A closed edge is two open halves.** A closed spine with more than one
  section does not build on a B-spline. A closed edge must be smooth where it
  meets itself, and a law on it must end at the size it starts (refused with
  that reason otherwise).
- **A closed edge's blend is sewn in, not cut (2026-12-18).** `_resurface`
  splits the two faces along the blend's tangent lines (a 1D split: the
  lines already lie on the faces, to 1e-13 sampled), drops the two strips
  between those lines and the edge, sews the blend faces into the gap and
  makes a solid. Then each edge's tolerance is widened to twice the largest
  gap between its 3D curve and its curves on its faces (sampled at 200
  steps): on a swept B-spline face that gap reaches 1.6e-6, over the edge's
  1e-7, and BOP calls it an invalid curve on surface. Measured on the spline
  outline's top and bottom rims and a spline boss's root, circular laws,
  constant and G2: 18 of 18 valid, edge tolerances at most 3.2e-6; names come
  through the split (`GFS`), the blend faces bring theirs from the wedge.
- **Do not BOP-check the wedge.** Its sides meet the blend face at zero angle
  (knife edges along the tangent lines); BOP flags those as faces crossing,
  on wedges whose cut is clean. The validator checks the part.
- Stress run, 66 requests (6 shapes x 6 laws, one edge and all): **66** build
  and validate since the sewing (60 with the cut). What the cut did with
  **circular laws on a B-spline outline**: it intersects each face with a
  blend face tangent to it all the way round, and that came back in kinked
  pieces (C0 edges 0.4-1.1 mm long) or missed, leaving the wedge behind as a
  second solid. Tried on the cut without enough effect: section counts
  3-37, max degree 3/5/8, forced C1, non-rational arcs (approximated to 1e-8,
  interpolated, degree-6/7 Beziers to 4e-8), strips rebuilt on the faces' own
  surfaces, fuzzy cuts to 1e-5, and a wedge reaching 0.2 radius past the
  faces so its sides cross them (3 -> 7 of 15).
- **An open curved edge is sewn in too (2026-12-18)**, where each end meets
  one flat wall (`_resurface_open`). The wedge is swept on along the edge's
  tangent past each end (`REACH` x the largest radius over the cosine of the
  wall's lean), trimmed at the walls' planes (a cut across the sweep, not
  along a face), and its blend faces sewn in; what the trim leaves on each
  wall's plane is a **cap**, taken out of the wall (convex) or added to it
  (concave, merged by `removeSplitter`). The trim fails or misses now and
  then, at one reach and not another, so reaches 4, 2, 6 are tried in turn
  until the part validates; each trim is checked for nothing left past a
  wall. A G2 end once left an edge BRepCheck rejected and BOP passed;
  `fix(1e-7, 1e-7, 1e-4)` repairs it, the validator still judges. Measured:
  a wavy wall's top and foot and a wavy rib's root, 7 laws each, circular
  and G2: **21 of 21** (15 with the cut); a constant 1 mm round equals OCCT's
  volume to 1e-4 (4701.1737 against 4701.1735), with one more face (the
  blend in three pieces: the sweep's spine is the edge and two tangent
  lines).
- **End walls that lean (a bug in the cut, found 2026-12-18).** A wedge ends
  on the plane square to its edge. On a wall leaning out that left a sliver
  standing (convex: 0.024 mm3 on a 1 mm round, 9 faces for OCCT's 7); a
  concave one stands out past the wall or stops short of it. The validator
  passed them all. A straight edge with a wall off square now goes the same
  way as an open curved one (spine: one line, so one blend face): walls
  leaning -12 to 5 mm in 20, convex and concave, **equal OCCT's volume to
  1e-4 and its face count**. Square ends keep the cut, and their names.
- **Any end wall (2026-12-18, #22).** An end is one or two walls (`_End`),
  each one surface (`_Wall`: a face, or several on one surface, as a fuse
  leaves them). A flat wall trims with a slab; a curved one with the piece
  of its surface the wedge crosses, pushed out along the edge's tangent.
  The piece is fitted to where each line of the end section, carried along
  the tangent, first crosses the wall (behind the end too: a round end
  bulges back over the edge; and only the first time: a boss narrower than
  the reach is crossed twice). Two walls: kept is behind both where each
  lies on the other's kept side (a point), behind either where not (a dent).
  A cap is taken out of the wall where a face of the part lies under it
  (a box's end, convex; a boss, concave), and added where none does (an end
  in the air, concave; a boss, convex): not by convexity. Measured against
  OCCT at 1 mm: rib top and root into a taller boss, a block's round end
  (convex, concave), a wall in two faces, a pointed and a dented end:
  **volume to 3e-4, its face count** (one fewer for the split wall: unified);
  laws and G2 on all of them build. A corner patch's edges reach their far
  walls the same way (a ruled loft past the end: `MakeFilling` against a
  swept blend face is an access violation); a bridge's cliff profile too
  (square, it left a lump at one leaning end and a notch at the other, of
  equal volume). A G2 concave foot of a spline into a boss was refused: cut
  at the first boss, BOP lost the whole sweep, at any order and up to a
  fuzzy 1e-5; a fuzzy cut at 1e-4 keeps the right piece (8.077 of 10.687,
  the pieces past the walls 1.241 and 1.370), so it is the last trim tried
  (2026-12-19).
- **Three walls, and runs (2026-12-19, #26).** An end of three or more
  walls is trimmed when they make a point (each on every other's kept
  side): behind all of them. Square, a point left a sliver (13 faces for
  OCCT's 12), and at a foot standing on a plate a lump through the wall
  leaning back over it (0.096 mm3). A dent of three (none on another's
  kept side) is trimmed only on a concave edge: the blend runs on into it
  until it meets all three (past all is what goes), where square left a
  flat face standing in its mouth (18 faces for 17) and OCCT fails. On a
  convex edge the trim failed BOP's check, and square is OCCT's part. A
  wall along the edge is where the edge runs on, without a corner, into another (a rounded upright, a round end):
  there is nothing to end on, and OCCT's fillet takes the whole tangent
  chain. The solver does too now (`surface.runs_on`, before pre-flight, so
  the diagnosis and the validator's volume bound see the run): the next
  edge at the size the blend has there, in the spec's form (a radius stays
  a radius, for OCCT), only onto an edge turning the same way (a convex top
  edge does not run on into a taller boss's concave root). Where two such
  edges are both asked for, no corner patch: each ends square at the join,
  where the sections are one; asked for at different sizes there, refused
  with the reason. Against OCCT: the point, its volume and face count; the
  rounded upright (convex, concave) and the round end, its volume and face
  count, laws and G2 with its face count. Still square: a dent of three on
  a convex edge. A wall tangent to the edge with nothing to run on into (a
  boss taller than the block, its front face tangent to it) stays square
  too, but the wedge is kept out of what lies behind the wall's surface
  (`surface._tangent_walls`, `_behind`: the whole surface, thickened into
  the material by 1.5 times the wedge's reach; the boss's face starts at
  the block's top, and the notch was below it). Square, it notched the
  boss (0.28 mm3 at 1 mm) and the validator passed it. Now OCCT's volume
  and face count, where OCCT's solid is invalid (corpus
  `top-into-a-tangent-boss`); the blend-boss edge's curves part by more
  than its tolerance, so `_cover_tolerances` widens it (to 1e-5).
- **Across several flats (2026-12-19, #29).** Pre-flight bounded every
  edge by its neighbours' lengths as if it met its faces square, and refused
  7 fillets stock builds on faceted parts: a 16- or 48-sided pad's top
  outline, an arch of flats, a roof of several. A fillet meets each face
  `r * cot(a / 2)` from its edge (`a` the wedge's angle; a fifth of `r` at a
  22.5 degree crease), takes `r * cot(b / 2)` of a filleted neighbour at a
  corner of angle `b`, and crosses a shallow crease (under 45 degrees, not
  filleted) onto the next flat, as OCCT's does on the roof
  (`feasibility._reach`, `_corner_reach`, `_room`). Only ever relaxed: the
  geometry says a star's points get a third of the old bound, and stock
  builds them, so they keep it.
- **Over a narrow face (2026-12-19, #30).** `bridge.bridge_across` (R3's
  family): where one face beside the edge is too narrow for the blend
  (diagnosed D2 or D5), the ball, held on the other, slides along it until
  it clears the part's outline, solved in the section square to the edge
  (`_roll`; 400 steps, then halving). The profile is the outline from the
  edge out to the contact, closed by the ball's arc. A 1 mm chamfer under a
  4 mm blend: tangent to the top, exactly the unchamfered block's fillet. A
  foot on 1 mm treads at 3: over the first nose, resting on the second's.
  Straight edges between flats, one radius, and the same outline at the
  middle and a tenth in from each end. It also builds `step-sliver` and
  `step-0.2` exactly (the step's nose), which sliver removal only offered,
  changing the part: R3 added to what they accept.
- **Chamfers, step 1: the baseline (2026-12-20, plan B4).** `corpus/run.py
  --chamfer` runs every case as a stock `Part::Chamfer` (worker mode
  `stock-chamfer`, distance = the case's radius, both sides) beside stock's
  `Part::Fillet`, judged by the same oracle; `--write` records
  `corpus/CHAMFER-RESULTS.md`. 26.3: 38 valid, 11 silently invalid, 37
  loud, 0 crashes, 19 laws n/a. Fillet valid but chamfer not on 13 (tangent
  chains: `filleted-box-all-edges`, `rounded-slab-top`; shallow creases:
  `faceted-arch-*`, `polygon-uprights`; silently invalid: `box-tiny-radius`,
  `shell-outer`, `pipe-cross`, `sewn-half-cylinders`), the other way on 2
  (`rib-root-meets-plate-edge`, `occt-1701-equal-radius`). 1.1.1 differs
  on `box-tiny-radius` (valid there).
- **Chamfers, step 2: validator and pre-flight (2026-12-20).** A chamfer is
  `(edge, geometry.Chamfer(d))`: radii, largest and smallest read its
  distance. The validator's budget is its triangle, `d^2 sin(a) / 2`
  (`geometry.chamfer_area`; a right angle when unknown): a fillet's budget
  rejects a correct 1 mm chamfer along 100 mm, which takes 50 mm3 where a
  fillet takes 21. Pre-flight's reach is 1 (it meets each face d away
  whatever the angle); `_corner_reach` and crossing a shallow crease as for
  fillets (with crossing turned off it refused `roof-eave`, which stock
  chamfers correctly). `--chamfer` adds a column, *freecad-blend checks*
  (worker mode `checks-chamfer`): pre-flight on the chamfer, then the
  validator on stock's result. Of the 11 stock chamfers the oracle fails
  (10 on 1.1.1) all are rejected; of the 38 good ones none is refused or
  rejected; 20 refused up front, all where stock fails or is invalid. The
  run fails if any of those three counts is not 0.
- **Chamfers, step 3: the panel and Part::Chamfer (2026-12-20).**
  `Chamfer(distance, other, first)`: `other` along the second face,
  `first` a point on the face `distance` runs along. OCCT (and so
  `Part::Chamfer`, which has no flip) gives d1 to the edge's first ancestor
  face, and that order changes when an upstream edit or an earlier pass
  rebuilds the shape: the same box with its faces reversed turns a stock 3 x 1
  into a 1 x 3 (`test_chamfer`). `geometry.chamfer_faces` orders the two for
  the shape at hand, nearest face to `first`. Distance and angle is turned
  into a second distance from the wedge (`geometry.by_angle`, law of sines:
  `d sin t / sin(pi - a - t)`); the AdvancedBlend keeps the angle
  (`Angles`) so it follows the faces. Pre-flight bounds each neighbour by
  the distance on the face it lies on. Strategies: `build` sends chamfers to
  `makeChamfer`, or a `Part::Chamfer` for mixed sizes; bridges and
  `surface_built` are not applicable. Degenerate edges (a cone's apex) are
  left out: `makeChamfer` raises "chamfer edge is degenerated" where
  `makeFillet` passes them by. `surface.runs_on` carried a chamfer's run on as
  a fillet (it copied only a size); it keeps the Chamfer now. The worker
  carries a chamfer in its law's place. Panel: *Kind* (fillet or chamfer),
  *Sized by* (equal, two distances, distance and angle), *Swap faces*, the
  first face highlighted with the edge; no suggestions or diagnosis for
  chamfers yet. Command *Chamfer edges*. Built by the tool over the corpus
  (each case's edges as chamfers, in the worker): valid wherever stock's is
  (38 on 26.3, 39 on 1.1.1), never one of stock's invalid ones; 19 refused
  up front, all where stock fails.
- **Chamfers, step 4: the surface builder (2026-12-20).** A chamfer's
  cross-section is a triangle: from the edge's point along each face its
  distance, straight back across (`surface.chamfer_profile`; the direction
  along a face from the rolling ball's construction at radius 1). Everything
  after the profile is the fillets': lofted on straight edges, swept on
  curved ones, sewn in, trimmed at leaning walls. `Chamfer.law` varies the
  first distance along the edge, the other keeping its ratio (so an angle
  stays an angle); OCCT has no varying chamfer, so only `surface_built`
  takes one. Constant, it is tried after OCCT's, as for fillets. Exact
  against stock's: an equal and a 3 x 1 box edge, a cylinder's rim (volume
  to 1e-9; the rim's cone in two pieces, swept in two halves). Meeting at
  corners: every wedge on the part as it is, their union cut once, which is
  exact for flat chamfers (no patch); flat faces, convex, square ends only.
  Three at a corner give a mitre to a point, stock a small triangle (1/12
  d^3 less on a box). Guard (`chamfer_overflow`): the diagnosis's walk into
  each face, against the distance on that face; refused where the room ends
  at a cliff, a sliver or another chamfer (D2, D5, D3), allowed through a
  hole or boss (D4). Without it the corpus gained 13 "valid" chamfers, among
  them a shell's rim cut right through its wall and a boss root's chamfer
  over the boss's top, valid solids the validator passes but not the chamfer
  asked for; with it 7 (6 on 1.1.1), each checked against its triangle's
  volume. A concave chamfer over a hole's mouth (`hole-by-a-wall-foot`)
  would put a lid on it: `_over_a_hole` is asked first, with the ball that
  reaches as far. Not yet: smooth runs (stock fails, and edge by edge fails
  at the joins), concave or curved corners, crossing a shallow crease
  (issue #31).
- **Chamfers, step 5: bridges and suggestions (2026-12-20).** The
  diagnosis measures chamfers: each face's setback is its share of the
  larger distance (a chamfer meets a face its distance away, no cot), its
  size the larger distance; another chamfer coming the other way counts at
  its distance. So `fit_radius`, the panel's Up to and Why, and R1's search
  for the feature in the way all read chamfers. Bridges marked `.chamfers`
  (R1, `rejoined`, R2) take them; R3 and `bridge_across` do not (a ball's
  arc). R1 builds `hole-by-a-wall-foot` and `hole-by-a-boss-root` as
  chamfers exactly (the concave chamfer that would cap the hole).
  Suggestions: R5 fits both distances together (`_fitted_chamfer`, a law of
  the first distance where the room varies; the ratio kept); R4's
  counterpart, `suggest_flat_across` (key `flat-across`): where the room on
  a face ends at a cliff, sliver or another chamfer and is the same all
  along, the chamfer keeps its distance on the wall and takes the narrow
  face's width (half of it, a ridge, when a chamfer comes from the far
  edge), built by `surface.build_chamfers` without the room check it is
  meant to pass (straight edges together, as at corners). Checked: a 1 mm
  rib at 0.6 a side, 0.5 each across the top; a 4 mm chamfer over a
  1.414-wide one, exactly its triangle. Partial and sliver removal as
  they are. **Worker bug, fillets too:** a suggestion whose specs are on
  the part it changed (sliver removal) raised in `encode_specs`, and the
  worker's ERROR dropped every offer of that request: the panel offered
  `step-sliver` nothing. Now sent without specs (only R5's are read back,
  and they are on the source).
- **Chamfers, step 6: the corpus column (2026-12-20).** `--chamfer` runs a
  fourth mode, `ours-chamfer`: the request as chamfers (`worker.chamfers_of`:
  a radius law or taper becomes a chamfer whose distance follows it), solved
  and, failing that, its suggestions judged by the oracle, then judged as
  the fillet column is (`_judge_treatment(..., chamfer=True)`). Labels:
  `Case.labels(chamfer)`, the fillet's unless `CHAMFER_LABELS` says
  otherwise: the six D2 cases and three D5 steps accept R4 (the flat across)
  in place of R3; `rib-root-meets-plate-edge` fits as a chamfer (stock's is
  valid); `polygon-uprights` and `faceted-arch-creases` overflow as chamfers
  (D3: a fillet reaches r cot(a/2), less than r, on their obtuse edges) and
  `faceted-arch-one-crease` runs off its flat (D2). With the fillet labels
  alone the run was already clean; the labels make it say what is right.
  26.3: 65 valid (6 stock failures, 3 of stock's invalid ones, 18 of 19
  varying), 37 overflow, 8 built exactly, 26 a right suggestion; 0 false
  refusals, wrong treatments, returned or suggested invalid, crashes
  (`CHAMFER_FAILURES` fail the run). 1.1.1 the same but `box-tiny-radius`.
  Not built and not overflow: smooth runs (a rounded slab, a filleted box,
  a shell's outer edges, sewn half cylinders), a pipe cross and tee, an
  L-bracket left unsplit: issue #31.
- **Chamfers: smooth runs and seams (2026-12-20).** A smooth run of
  chamfers (`rounded-slab-top`) is built as corners are: every wedge on the
  part as it is, their union cut once (`build_chamfers`, now whenever the
  edges share a vertex); one after another, the next chamfer's faces were
  the ones the last had cut. Exact: 4.5 along 56 of straights plus the
  corners' turn, 308.549. A chamfer on a circle across a face that runs in
  to its centre may reach the centre, not past it (`_past_the_centre` in
  `chamfer_overflow`): `rounded-slab-top-oversized` is a chamfer overflow
  (`CHAMFER_LABELS`: D3, R5), where the fillet rolls over the corners. At
  the centre exactly the sweep does not build; a constant section on a
  circle is then revolved (`_revolved`): `filleted-box-all-edges`, 3 over a
  fillet of 3. A seam between faces that meet flat (`geometry.has_corner`:
  tangent faces, split coplanar ones) is left out of a chamfer, in
  `strategies._chamfer` and `surface_built`; `makeChamfer` fails on it
  outright. `pre_healed` drops seams before merging faces and maps an edge
  split by one onto the merged edge (`locate(..., extended=True)`, one spec
  per merged edge, declined if the halves differ): `l-bracket-unsplit`, the
  same as stock on the merged part. `in_passes` skips a pass with nothing to
  cut. Corpus 26.3: 70 valid (11 stock failures), 38 overflow, 10 built
  exactly, 25 suggested; R1 now also builds `plate-hole-near-edge` and
  `blind-hole-near-edge` as chamfers. Fillets unchanged. Left: the shell's
  outer edges (through its 1 mm wall), sewn half cylinders, pipes.
- **Chamfers: inside corners, and a chamfer demo (2026-12-21).**
  `_chamfer_corners` lets inside (concave) chamfers meet at a corner:
  `build_chamfers` cuts the outside wedges' union and fuses the inside
  ones', so where inside chamfers meet their union fills the inside mitre.
  `pocket-floor` as stock's exactly; `shell-inner` 4 x 27/12 less than
  stock's, which fills a small triangle more at each corner (the inside
  twin of item (c)); a taper round a pocket floor, which stock cannot vary,
  built and validated. Refused: an outside chamfer meeting an inside one
  at a corner ("an outside chamfer meets an inside one at a corner"): what
  one cuts the other fills, and their union is not the corner (measured:
  `l-bracket-inner-corner` and `rib-root-meets-plate-edge` differ from
  stock by amounts no corner rule accounts for); built right, the fill
  would come first and the outside chamfers run on along the edges it
  makes. The corpora do not change: no case has inside chamfers meeting
  where stock fails or the chamfer varies. **Sweep fix:** away from the
  origin, a chamfer reaching an arc's centre (`filleted-box-all-edges`)
  made the sweep raise ("gp_Dir() - input vector has zero norm") rather
  than come out bad, so the revolve never ran; it now runs on either.
  **Demo:** `demo/AdvancedBlend-demo.FCStd` renamed
  `AdvancedBlend-fillet-demo.FCStd`; `make_demo.py --chamfer` builds
  `AdvancedBlend-chamfer-demo.FCStd` from 34 cases (`CHAMFER_SECTIONS`,
  stock from the worker's `stock-chamfer` mode, accepted suggestions by
  `Case.labels(chamfer=True)`); as a macro it builds both
  (`FREECAD_BLEND_DEMO_KIND` for one). Notes are named for their case
  (FreeCAD numbered repeated labels, "fails011"). Stock's chamfer on
  `rounded-slab-top-oversized` is drawn spiking far past a bounding box
  that looks right, so it is hidden by name (`DRAWN_SPIKES`).
- **Chamfers: mixed inside and outside corners (2026-12-21).** Stock's
  corner where an inside chamfer ends square on a face whose two edges
  along its faces are chamfered outside (an L-bracket's end, a shell's inner
  rim), measured on a bare L: one flat face from the end face's corner
  through the inside chamfer's cross-section `d` along it; the outside
  chamfers stop where it starts, `d` from the corner. Built
  (`surface.MixedCorner`, `mixed_corner`): the inside wedge filled whole,
  the outside wedges on a span starting `d` short of the corner
  (`_short_of`), then the tetrahedron beyond that face cut away, its corners
  V + d u1 - d u2, V - d u1 + d u2, V + d (u1 + u2), V + 2d x + d (u1 + u2)
  (x along the inside edge, u1 and u2 along the outside ones). Fill before
  cut now. Same solid as stock's (no symmetric difference, the same 12
  faces); `l-bracket-inner-corner`, `-large` and `shell-all-edges-2mm`
  differ from stock by exactly their other corners' d^3/12 each. Only a
  square corner, one distance, constant, ratio 1: elsewhere stock's corner
  is not this plane, so those are refused by name (and the rib root that
  meets a plate's edge, another arrangement). Corpus: `shell-outward-all-edges`
  is built (its fillet label said overflow; as chamfers every edge has its
  room, the rounded corners' seams nothing to cut: labelled fitting), 71
  valid, 4 of stock's invalid ones rescued. R4's flat across is no longer
  offered on `step-sliver-all-edges`, `occt-1808-all-edges` and
  `shell-all-edges-4mm-oversized`: its two distances meet inside chamfers
  at corners this does not build (R1 or R5 still offered).
- **Chamfers: mixed corners with two distances (2026-12-22).** Measured on
  the bare L against `Part::Chamfer`: with the inside chamfer one distance
  `d`, and the outside ones alike, `e` on the end face and `w` on the
  inside chamfer's faces, stock's corner is still one flat face, from the
  outside chamfers' lines on the end face (`d` out from the corner) to the
  inside chamfer's cross-section `w` along it; the outside chamfers still
  stop `d` from the corner (the inside one's distance, not their own). Its
  plane in (x, u1, u2) is -(e/w)s + a + b = d - e, so the tetrahedron's
  corners are V + d u1 - e u2, V - e u1 + d u2, V + d (u1 + u2),
  V + w(d + e)/e x + d (u1 + u2). Same solid as stock's for every (e, w)
  tried (0.5 to 3), 12 faces. Two distances on the inside chamfer, or
  outside ones unlike, and stock's corner face is twisted (its edges no
  longer parallel): refused by name. R4's flat across is offered again on
  `occt-1808-all-edges` and `shell-all-edges-4mm-oversized` (their rims keep
  `d` on the wall). Not on `step-sliver-all-edges`: its inside chamfer has
  two distances (1, 0.05) and a rim edge 0.05 long, and stock fails there
  too (R1 still offered).
- **Chamfers: round any outline (2026-12-27).** **A bug, valid and wrong:**
  where two chamfers of one kind meet and the outline turns inward (an L's
  top, a square boss's foot), each wedge ended at its edge's end and a post
  was left standing (d^3/3 at a square corner), which the validator passed;
  a varying chamfer round an L came out so. What is missing lies under both
  chamfers run on past the corner, so their common part is cut (or filled)
  too (`_turns_in`, `_turn_in`, `_overrun`: along the line, or round the arc
  between faces turned about its axis; other curves refused there by name).
  Corners at any angle, and arcs into them, are no longer refused. A curved
  wedge ends square, which left 2.9 mm3 before a wall leaning away where the
  arc's chamfer was the larger (equal ones hide it: the neighbour's wedge
  covers it): its end section is carried on and trimmed at the wall
  (`_run_outs`). Keep what lies before the wall rather than cut what lies
  past it: round a curved wall the run comes out beside the piece past it.
  Against stock's (no symmetric difference), equal, unequal and with two
  distances: L, hexagon, triangle, vee, D, an arc bulging out or in, a
  keyhole, two cylinders fused, and an L's, a hexagon's and a keyhole's
  foot. More faces than stock's on the last cylinders and the keyhole (the
  cones stay in pieces). At a spline's end the chamfer runs on along the
  tangent, stock's along the curve: 0.05 mm3 apart at 2 beside 0.5. Refused:
  a curved edge leaving its corner nearly along the next wall (stock fails
  too). Corpora unchanged. Left: a D's uprights (seams along a cylinder, so
  `law-round-a-d`), other mixed corners, pipes.
- **Demo (2026-12-19).** `demo/make_demo.py` builds
  `demo/AdvancedBlend-demo.FCStd` (now `AdvancedBlend-fillet-demo.FCStd`)
  from 33 corpus cases: before, stock's Part
  Fillet, and the feature the panel would write. Built headless always (as
  a macro it runs itself in a process of its own, then opens the file to
  colour it): built in the GUI, every recompute re-ran each failed stock
  fillet, slower with every row. Stock's outcome comes from the corpus
  worker in its own process (`occt-1822-oversized` crashes the kernel).
  `rib-top`'s stock solid (invalid, non-positive volume) hangs FreeCAD
  26.3's display at 1 GB when shown, so it is not built; a hidden object is
  not meshed. A stock solid spiking past 1.5 times its part's box is
  hidden. Colours by Label2 (what each object is); the 3D labels are
  short, their tree names say it in full. Bash's `timeout` does not end a
  hung FreeCAD window and a Python timer cannot fire while the mesher holds
  the GIL: probes kill from PowerShell (`WaitForExit`, `Stop-Process`).
- **A hole through the edge (2026-12-18, #25).** A hole narrower than the
  blend splits its edge and leaves each piece no wall to end on (no wall
  the whole section crosses: `Unreachable`, so square, a ridge between the
  pieces). When every piece of one curve is asked for with the same radius
  or law and what lies between them is a hole (`bridge.rejoined`: from the
  walls at each gap, across concave or smooth edges to convex rims), the
  hole is suppressed, the edge blended whole, the hole cut again: R1, first
  in the order, since the plain ways succeed square. A law then runs over
  the whole edge, as before the hole. Restoring a hole (here and in R1)
  now carries it on past its mouths along its walls (a cylinder's axis, or
  the direction flat walls share) through what the blend added there: at a
  wall's foot the fillet bridged the hole. One tool, the hole and that
  prism fused and refined; cutting twice left curves off the hole's wall.
  Against OCCT's round of the whole edge then the hole: through, blind,
  slot, two holes, a wall's foot: **volume to 3e-4, its face count**. A boss
  on the edge is left to the end walls; one piece asked for alone, too.
- **No lid over a hole (2026-12-18, #27).** A concave blend adds
  material, so the surface builder's wedge filled a hole in the face by a
  wall's foot and left a lid on it; pre-flight let it by (the hole is no
  reason to refuse), so R1 never ran. The surface builder now steps aside
  for a concave edge whose diagnosed obstacle is a hole (its faces below
  the face, not above: a boss), and R1, whose restore carries the hole up
  through the fillet, builds it. Convex past a hole or boss, and concave
  past a boss, it built right already (a cut, or a union, either way). R1
  takes laws and G2 now: its blend is the plain solver's. Against OCCT's
  round then the hole taken right up: through, blind, a pocket, a hole in
  the wall: **its volume and face count**.
- **Stations opposite every edge in the faces (2026-12-18, #28).** The
  diagnosis walked from 11 stations spread along the edge, so a hole
  narrower than the gap between two was walked past: round a boss's foot
  (34 degrees apart) a hole 0.3 mm from it was never seen, D6, and nothing
  built; on a straight foot only a hole at a station was found. Now each
  edge of the support faces adds the station on the edge nearest it, where
  the walk runs into its rim (D4). A Diagnosis keeps its `stations`; R5's
  fitted law reads them. The boss's foot by a hole: R1, OCCT's round then
  the hole, **its volume and face count**.
- **Blending changed the part (a bug, found 2026-12-18).** `removeSplitter`
  on a result reshaped faces it shared with the input in place (a round
  end's cylinder grew from 316 to 718 mm2), and the next blend of the same
  part went wrong. Unified on a copy now; `_inside` meshes a copy too.
- FreeCAD's volume of these B-spline solids is good to ~0.1 mm3 (a spline
  slab reads 2701.01 against 2701.17 from area x height); compare wedges
  with an integral along the edge, not result volumes (ours 18.5919, the
  integral 18.5941, OCCT's 18.608).
- Names: both halves' blend faces are mapped as generated from the edge.

Not swept: curved edges meeting other blended edges in tangent chains, and
bridges (`applicable(..., curved=False)`): their
profiles take one face normal for the whole edge.

## Corner patches (2026-12-17; first tried 2026-12-16)

Shipped in `corner.py` for corners where every edge is blended, straight,
between flat faces, all convex or all concave (circular or G2): of one
constant size, of any sizes since 2026-12-22, or under a law since
2026-12-23; with curved edges since 2026-12-24 (below). Each wedge stops short of the corner (`surface.wedge(...,
span)`) where the blends' strips cross on each face, so the blends' end arcs
meet end to end. `MakeFilling` covers the hole, G1 to each **wedge's** blend
face (`setResolParam(3, 30, 3)`, `setConstrParam(1e-6, 1e-6, 0.001, 0.01)`;
G2 needs the tight ones). Then the base's cap faces and corner squares are
dropped, the patches sewn in, and each patch edge's tolerance set to 1.5x its
gap (3D curve against its curve on each face, what BOP's
InvalidCurveOnSurface measures), capped at `MAX_TOLERANCE` = 1e-3 mm; a larger
gap refuses the corner. Validation's BOP check has the last word.

| (26.3) | volume | OCCT | worst patch tolerance | BOP |
|---|---|---|---|---|
| box corner, r 2 | 975.549 | 975.587 | 3e-4 | clean |
| box, all 12 edges, r 2 | 907.400 | 907.705 | 3.5e-4 | clean |
| box, all 12 edges, G2 r 2 (`g2-box-all-edges`) | - | n/a | 6.8e-5 (1e-3 at degree 3) | clean |

G2 corners fill at degree 4 with a finer approximation (`corner.PATCH`);
circular ones stay at degree 3, which keeps them closer to OCCT's sphere.
Patch tangent to its blends to 0.002 degrees. A 12-edge box takes ~2.5 s, a
third of it validation's BOP check.

Measured and left out:

- **Different sizes at a corner, square ends** (1, 2, 3): one stopping
  point per blend cannot meet both its faces' crossings, so the hole has
  straight pieces on the faces too. A patch with those pieces (G1 to the
  planes) builds, but strays 1-3e-3 mm. Stopping the blends further back
  (1.3-2x) makes every case worse, even the even one. **Done instead
  (2026-12-22): slanted ends.** A blend whose two crossings (its strip
  border meeting each neighbour's, at V + (w_j d_i + w_i d_j)/sin theta)
  are at different distances ends on the plane through both, the one
  slanted least from square (normal: the edge direction less its part along
  the chord). Its wedge starts at half the nearest of the crossings and the
  plane's meeting with the edge (`Corner.setbacks`), is trimmed by a
  half-space there (`_trimmed`), and its end curve is the cap's edge on the
  blend face (an ellipse on a circular blend: exact), so the end curves meet
  end to end again. Even corners keep their square ends, untouched.
  Patched at degree 3 with the finer approximation (10, 15) (`SLANTED`):
  the circular and G2 settings each failed BOP or strayed past the cap on
  one of a box corner (0.5, 3, 1.5), a 37-degree prism corner, a G2 box
  1, 2, 3. Measured (26.3), all BOP clean, tolerance at most 8.3e-4:
  box corners (1, 2, 3), (2, 2, 1), (3, 1, 1), (0.5, 3, 1.5) within 0.45 mm^3
  of OCCT's corner (another shape) and the same away from it; a box with
  every edge at 1, 2, 3 (892.70 to OCCT's 891.11; 2 s) and as G2; inside
  corners (a room's, 1, 2, 3; a pocket's walls 1 and floor 2, within
  0.05 mm^3). **`_gap` refines** round its worst sample (`REFINE`): a
  patch's gap can peak between samples (1.0e-4 at 41 points, 1.53e-4 at
  801, and BOP measures the peak), which left the 1, 2, 3 box's edges just
  short. A boolean between our uneven corner and OCCT's own finds no common
  volume (two near-coincident free-form corners); against anything else
  (a box, a cylinder, OCCT's moved) it is right. Corpus:
  `g2-box-mixed-radii` built (26.3 and 1.1). Not reached: R3's cliff
  corners (#10), whose blends are built one by one and meet an unblended
  upright at the corner.
- **Radius laws into a corner**: `MakeFilling` against a lofted law blend
  was an **access violation** on every case tried. **Done 2026-12-23.** The
  crash was the curve, not the support: each end curve was the profile
  wire's edge, a copy with no curve on the support face; against a ruled
  constant wedge OCCT got by, against a loft `build` dereferenced nothing.
  Given the blend face's own edge (`_own`), every law builds. Two more
  things a law needed: the setbacks' fixed point converges by about the
  law's slope per pass (0.2 for a bulge 2-3-2 on 10 mm: 6e-4 out after the
  old 6 passes, the wedges' ends then not meeting), now up to 60 passes and
  refused unsettled, each crossing iterated at its own station on its own
  face (a slanted end crosses its neighbours at different stations, where a
  law is different); and the wedges fused before the cut (three touching
  law wedges cut at once left the box whole, though each alone and their
  union cut right). The slanted cap is found by its plane, not through the
  crossing (a loft runs a little off the strip border between stations).
  Measured (26.3), all BOP clean, tolerance at most 5.3e-4: a box corner
  under a bulge 2-3-2, ramps 1-2.5 and 0.5-4, circular and G2; a law beside
  constant edges; a room's inside corner; the 37-degree prism corner; every
  edge of a box at the bulge (6 s) and at a ramp 1-2 (945.14, between r 2's
  907.40 and r 1's 975.55). Corpus: `law-at-a-corner` built (26.3 and 1.1),
  19 of the 20 beyond stock.
- **Curved edges at a corner (done 2026-12-24).** A curved edge lies on a
  curved face, whose other edge at the vertex is then a seam the face curves
  across (a D's arc, its flat and the seam down the cylinder), so this took
  two things. (a) A straight edge with a cylinder along it, axis its way
  (`surface.along`), gets the rolling ball's exact section (`rolled`): the
  ball touching the cylinder's circle, the side on it an arc; the same at
  every station, lofted and cut as a flat edge is. Constant and round only (a
  loft of arcs of different lengths leaves the cylinder); laws, G2 and
  chamfers there are refused. A lone seam on a D or a round notch: OCCT's
  volume to 1e-12, r 1 and 2. (b) The crossings are found on the wedges
  themselves (`_general_slants`): each wedge's tangent line on each face at
  the corner (its blend face's edge lying on it), where it crosses its
  neighbour's, the nearest crossing to the vertex (a D's arc crosses the
  flat's line again at its other end); each wedge trimmed at the plane
  through its two crossings, square when they are at one station, within a
  ball round the vertex (a half-space would take the far end of an arc
  that turns back too); the cap found near its own corner (a D's arc ends
  on one plane at both). Straight wedges start `START` = 1e-3 short of the
  vertex, swept ones run to it; a swept edge must end at corners both ways,
  or run on smoothly. Patched as slanted ends are. Measured (26.3), all BOP
  clean, tolerance at most 1.5e-4: every edge of a D at r 1 (1544.645 to
  OCCT's 1544.672) and 2 (1466.105, 1466.415); a major segment, its arcs
  240 degrees and split by the cylinder's seam (within 0.002 mm^3); a round
  notch's corners (0.011) and a D pocket's floor, all concave (0.013); a D
  uneven (arc 2, flat 1, seams 1.5), a bulge and a ramp on its arcs, G2 round
  its top and bottom. Corpus: `d-prism-all-edges`, `law-round-a-d` built.
- The 2026-12-16 attempt cut a sphere round the vertex: the hole's edges are
  then intersection curves, and BOP rejects them (InvalidCurveOnSurface)
  whatever tolerance sewing gives them. Bounded by the blends' own end
  curves, the gap is small enough to cover.

## Face-to-face blends (2026-12-25)

`face_blend.py`: a rolling ball between two faces that share no edge, asked
for in *Blend faces* (`face_panel.py`, two faces of one object selected) and
stored as an AdvancedBlend of `Kind` "Face to face" (`advanced.create_faces`),
the two faces in its `Edges` link so toponaming keeps them. Between two flat
faces the ball's centre runs along a line, and the blend is the edge blend
their planes' meeting line would have had: `surface._profile` (round or G2,
constant or a law along the line) lofted along that line, which is not an
edge of the part. Convex when each face lies behind the other's plane (the
ball inside: removing), concave when each lies in front (filling).

- **The corner made whole first.** A plain cut of the wedge missed where the
  ball's arc lies outside the part: a 1 mm chamfer under an r 1 round came
  back unchanged, valid and wrong (the arc sits outside a leg-1 chamfer up
  to r 1.707). So the triangle between the planes' line and the two tangent
  lines is filled (convex) or emptied (concave) before the wedge is cut out
  or fused on: `(part | corner) - wedge`, `(part - corner) | wedge`. Whatever
  lay between the faces (a chamfer, two facets, a land) goes, and the result
  is OCCT's own round on the sharp edge: to 1e-13 at r 1, 2 and 3 on a
  chamfered box, an inside chamfer at r 1 and 2, two facets at r 3, a 60
  degree tip at r 2. A law and G2 match the surface builder's on the sharp
  edge to 1e-6. The corner is lofted as the wedge is (ruled under a law, its
  tangent lines parted from the wedge's between stations: 122 faces, BOP
  failed).
- **The extent**: where the ball's two tangent lines lie on their faces,
  each line clipped by its face; refused when they end at different places,
  run off a face (the ball misses it at that size), or cross a hole or a
  notch. Parallel faces, faces sharing an edge, curved faces: refused by
  name. A relief groove at an inside corner stays, a tunnel under the round
  (only the triangle is filled); an enclosed hollow would be refused.
- **Feature**: `face_size` reads Radii/EndRadii/Laws/Section as one size;
  `Kind`'s enumeration grows on restore for files saved before it had three.
  Re-solves on every recompute (a box made longer under the chamfer: still
  exact). A lost face says so; there is no fingerprint for faces yet.
- **Curved faces (2026-12-25, later)**: the same construction about the
  corner the two surfaces would make (the *apex*), in two more families
  where it is exact. *Revolved*: a plane square to an axis and cylinders or
  cones on it (a boss's or a hole's rim, a boss's root, a frustum's rim): in
  a half-plane through the axis both traces are straight, so the flat
  section at their crossing, turned 360 degrees, is the blend, round or G2,
  constant; the tangent circles checked on their faces at 12 angles. OCCT's
  round on the sharp rim to 1e-12 (boss rim, hole rim, boss root at r 1 and
  2; frustum rim at r 2; at r 1 the ball touches the cone inside the chamfer
  and is refused, rightly). *Extruded*: planes and cylinders running one way
  (a D's seam, a D pocket's seam, two cylinders): the traces in a
  cross-section are lines and circles, the apex where they meet, the
  section `surface.rolled`'s exact one, constant and round; OCCT's round on
  the sharp seam to 1e-11, two cylinders to 4e-7 (OCCT's own chamfer fails
  on that lens). Convex when the apex lies in the air. **Shared edges**: a
  D's flat and its cylinder share the other seam, so faces sharing an edge
  are refused only when the corner to round is that edge (planes: any
  shared edge; curved: an apex on a shared edge's curve), and the apex is
  the surfaces' meeting nearest both faces. The corner wire keeps the
  apex-first triangle where the sides are straight (begun at a side's end,
  a lofted law's corner left the wedge between stations, BOP failed).
- **Laws on curved faces (2026-12-25, later still)**. *Round an axis*: t
  runs from the first curved face's seam (its u = 0, where the sharp rim's
  circle starts) round its axis's way, and must end at the size it starts,
  as a closed edge's law must. The sections, the flat one turned to each
  station, are swept along the apex's circle in two open halves through
  `surface._sweep_piece`, as a closed edge's law is (a closed spine with
  several sections does not build). Against the surface builder's law on
  the sharp rim: G2 to 1e-12 and a symmetric round law exact; a lopsided
  round law within 1e-3 mm^3 (points on the edge path's blend face within
  1.6e-3 of ours, where a law begun elsewhere or turned the other way lies
  0.3 mm off); the panel too, and after the cylinder grew upstream.
  *Running one way*: round only. Lofted, a section's side on a cylinder is
  a B-spline only near it, and BOP fails against the face it nearly lies on
  (the cut took nothing off, or left no solid); so the corner here is the
  faces' own half-spaces within a section that reaches out past the faces
  and crosses them halfway between their edge nearest the apex and the
  tangent point (at the tangent point, its edge and the wedge's, each only
  near the other, left slivers), and the wedge is swept along the apex
  line. Even so a ball changing size along a cylinder, tangent to it along
  a curve, splits the part or leaves no solid under plain BOP now and then
  (also when cut from the sharp part, edge-blend fashion), so the Booleans
  are tried plain, then fuzzy at 1e-4 and 1e-3 mm (`FUZZY`), the first
  sound result kept: plain 4 of 6 laws, fuzzy 10 of 12; a four-point law on
  the pocket and a law whose tangent point lands exactly on the chamfer's
  edge are refused as not sound. Linear and bulging laws match the swept
  wedge cut from the sharp D to 1e-7; the pocket gains what the D loses.
- **G2 running one way (2026-12-25, last)**: `surface._rolled_g2`, the
  flat G2 quintic with its tangent points set back `G2_SETBACK` times as far
  along each trace (along the circle on a cylinder), its third pole moved
  5/4 a^2 / r towards the circle's centre so its curvature where it meets
  the cylinder is the cylinder's (a quintic's end curvature is 4/5 h / a^2):
  1/R on the cylinders and 0 on the flat to 1e-9, on a D's seam, a
  pocket's and two cylinders; it takes off 1.45 times what the round does,
  as on flat faces. Constant and under laws; a bulging G2 law on the pocket
  is refused. **A Boolean that takes nothing off**: a G2 law on the D came
  back the sharp D, sound to the validator (the chamfer filled in, nothing
  rounded), so `build` now checks the wedge took off (put on) all of its
  volume, to 1e-3 of it, and raises if not, so the next fuzzy value is
  tried. The edge path still builds only round along a seam (`_edge_scope`).
- **Spheres and tori (2026-12-26)**: in the revolved family. A torus has
  its axis; a sphere turns about any line through its centre: with a plane
  the plane's normal through it, with another sphere the line through both
  centres, with anything else that thing's axis if the centre is on it
  (`_common_axis`). In the half-plane a sphere's or torus's trace is a
  circle (`_meridian`), the apex where the traces meet (`_meet`: the meeting
  off the axis's far side, not on a shared edge, nearest both faces), and
  the section `surface.rolled` given those traces (it now takes a
  `traces` function), turned 360 degrees; between straight traces still
  `_profile`, so the earlier results stand. Exact: the blend is a torus
  every point of which is r from the ball centre's circle, and that centre
  r from both surfaces, to 1e-14 (a cap's rim, a domed boss's root, a ball
  half sunk in a box, two spheres). OCCT's round on the sharp edge agrees to
  1e-5 to 8e-5 mm^3: OCCT's blend against a sphere or torus is a B-spline
  near the torus. A plane and a torus at r 2 to 4e-6; OCCT builds no round
  at r 1 or 3 there. Laws and G2 round a sphere build on a domed cap, a
  dome's root and the sunk ball; a lopsided round law on a sharp (60
  degree) cap's rim and on the flat torus is refused (BOP's
  curve-on-surface and C0 errors where the swept face meets the sphere,
  plain or fuzzy, even with the corner built from the faces' half-spaces,
  which `_behind` now makes for spheres, tori and cones too). A ball too big
  for the corner (r 3 on a 5 mm cap) is refused as not fitting, no longer
  as a failed construction; a construction no fuzzy value makes sound now
  says the blend could not be joined to the part soundly.
- Not done: other surfaces (B-splines,
  surfaces of revolution and extrusion) and curved pairs that neither share an axis nor run one way
  (the ball's centre on the intersection of offset surfaces), more than two
  faces (face sets), a full round of three faces, and a corpus column (the
  corpus is edge requests).

## Bridges (2026-12-16/17; plan in workspaces/freecad-blend-BRIDGE-PLAN.md)

A blend that does not fit as asked is no longer just refused. **Diagnosis**
(`diagnosis.py`) walks into each support face, square to the edge, at 11
stations, and finds what the contact line runs into: the fit radius there and
the class. Order matters: an obstacle (an inner loop whose walls are smaller
than the face) beats an overlap even when its rim is requested too; a support
face narrower than half the radius is a sliver whatever bounds it; neighbours
sharing a vertex with the edge are ignored (corners are pre-flight's job,
and counting them flagged the star's points). Measured: straight edges between
flat faces, and circles where a cylinder meets a flat face square to its axis
(the walk is radial on the plane, along a generatrix on the cylinder, and its
direction is taken per station). Walking a disk toward its centre the blend
meets itself across the chord: shared like an overlap, with the radius where
the chord lands, it gives the disk radius (`cylinder-rim`: 5). A contact line
that only just reaches the face's edge does **not** fit (`fits_as_asked` is
strict): OCCT fails there (`boss-root-oversized`: D2 at 6, now offered 5.82
in 0.05 s instead of a bisection). Anything else is unmeasured and falls back
on `feasibility`.

**Exact bridges are strategies** at the end of `strategies.ORDER`
(`PLAIN + bridge.EXACT`), so they get validation, crash isolation and "last
strategy first" for nothing. A pre-flight refusal no longer stops the
solver: it skips OCCT's own attempts and runs only the bridges.

| Recipe | Built how | Guards |
|---|---|---|
| R1 `bridge_r1` | `defeaturing(feature faces)` → solve plainly → cut what the suppression added, fuse what it removed → second pass for the feature's own edges | feature = walls on the inner loop, grown onto faces whose *outer* loop they reach (a blind hole's floor) but not faces holding them as an inner loop (a through hole's far side); all lost edges must rebuild |
| R2 `bridge_r2` | the surface builder past pre-flight | only for obstacles, and only if the blend fits once the features are suppressed (else r=30 on a 20 mm box "built") |
| R3 `bridge_r3` | surface builder with a cliff profile: arc of the radius asked, tangent to one face at `s = w cos a + sqrt(2 r w sin a - w^2 sin^2 a)`, through the far edge of the other | the cliff side is the face too narrow for the setback (the other face may end at a sharp edge too); the tangent face must hold `s` |

Every bridge then passes `changed_outside`: no point of the symmetric
difference farther than 2.2 r from the requested edges.

**Suggestions** (`bridge.suggest`) are validated but never built by the solver:
R1 partial (the feature's own edges left out), sliver removal (the sliver plus a
neighbour suppressed; edges found with `locate(extended=True)`, since they get
longer; a lost edge with a parallel edge now within two sliver widths is
carried there, so only the step's own edges are left out), R4 full round (the
circle tangent to the narrow face and both flat walls, from four linear
equations, so slanted and tapered walls too; corner quadrilaterals less that
circle, extruded along the parallel edges, cut or fused), R5 fit (per-station
`min(asked, 0.97 fit)` as a law, a plain radius, or a scale found by bisection
when nothing could be measured). The panel lists them; Preview ghosts what each
changes in the scene graph (no document object); Apply rewrites the radii (R5)
or stores the recipe in the AdvancedBlend's `Accept`, which `execute` rebuilds
via `bridge.accepted` and refuses loudly if it no longer validates.
`BridgeShape`/`BridgeNote` record what the last bridge changed.

**Naming**: surface-built faces are declared generated from their edge
(`wedge.mapShapes([(shape.getElement("EdgeN"), blend_face)], [], "BRG")`, with
`wedge.Tag = shape.Tag`). A downstream link then follows the face across
renumbering and law changes. A split edge loses the link, exactly as an OCCT
fillet's face does (measured). FreeCAD 1.1's `getElement` returns sub-shapes
with no map, so there the names stay wedge-derived.

**Expand to stock features**: an as-asked `all_at_once` blend becomes a
`Part::Fillet`. An R1 blend whose base is a `Part::Cut` (or `Part::Fuse`) with
the hole (or boss) as its tool becomes a `Part::Fillet` on the Cut's own base,
made the Cut's new base: the fillet before the feature, which is R1's result,
all stock (`feature._fillet_before_feature`; checked against the blend's
volume and undone if it differs; probed in the GUI, one undo restores it).
Every other bridge says why it stays.

Corpus: 78 cases, 27 labelled with an overflow class and the treatments that
are a right answer (`Case.overflow`, `Case.accepts`). 5 rescued exactly, 20
offered an accepted suggestion, 0 wrong treatments, 0 suggestions invalid, on
both builds. R6 (staged) measured and dropped: the two overflow cases with no
offer (`rib-root-meets-plate-edge`, `shell-outward-all-edges`) are OCCT failures at any radius.

## Next

B2, remaining: curved edges in tangent chains, faces that curve across the
edge (beyond a cylinder along a straight one: spheres, tori, laws there),
and face-to-face blends on general curved faces or face sets. Bridges, remaining: R2 and R3
on curved faces (`Surface::Extend`), R3 where cliff edges meet at a corner
(`pocket-floor-oversized`), diagnosis of circular edges (`boss-root-oversized`).
See `workspaces/freecad-blend-ISSUES.md`. B3 stays unstarted: the corpus
shows the radius law and G2 gaps served by surface-built blends where they are
in scope, so no native binding is needed yet.

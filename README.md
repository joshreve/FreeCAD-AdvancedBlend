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

- **A blend panel.** Select edges and choose *Blend edges*. The panel lists them
  with a radius each, an optional end radius (a taper) or a radius law, and the
  largest radius each edge can take, shown in red when exceeded. *Whole smooth
  run* adds every edge that carries on without a corner. *Check* says whether
  the blend works, and if not, which edges are too big and by how much.
- **Face to face.** Select two faces that need not share an edge and choose
  *Blend faces*: the ball rolls on both, and whatever lies between them goes,
  taken off (a chamfer or a narrow land rounded over) or filled (an inside
  chamfer rounded). A radius, a law along the blend, or G2. Between two flat
  faces, faces about one axis (a chamfered boss or hole rim, a boss's root,
  a sphere cap's rim, a domed boss, two spheres, a torus) or planes and
  cylinders running one way (a D's chamfered seam), it is
  exactly the round the faces' own corner would have had (G2 meets a
  cylinder with its curvature); a law round an axis starts at the face's
  seam; stock
  `Part::Fillet` cannot be asked for it at all. It refuses with the reason
  when the ball misses a face, the faces are parallel or already share an
  edge, and keeps the two faces through upstream renumbering as edges are.
- **Chamfers.** *Chamfer edges* opens the same panel on chamfers (or switch
  *Kind* there): an equal distance, two distances, or a distance and an angle.
  *Swap faces* moves the first distance to the edge's other face, and the face
  it runs along is highlighted with the edge. Each distance stays on the face
  it was asked for when an upstream change reorders the faces, where stock
  `Part::Chamfer` swaps them without a word. Checked before and after it is
  built as fillets are; a plain one is written as a native `Part::Chamfer`.
  Beyond stock: a distance that varies along the edge (an end distance, or a
  law), built from cross-sections as fillets' laws are, on straight edges
  and curved ones alike. When a chamfer does not fit, the panel says why
  and offers what would: the distance fitted to the room (both faces'
  together, so an angle stays an angle), the flat taken right across a
  narrow face with its distance on the wall kept (or, where chamfers come
  from both sides, meeting in a ridge), or a sliver removed. A hole in the
  way is suppressed, chamfered past and restored, as for fillets.
- **Pre-flight and diagnosis.** Measures how far each blend can reach across
  its faces, says what is in the way (a hole, another blend, the face's edge, a
  sliver) and the largest radius that fits, before OCCT is asked.
- **Bridges.** When a blend does not fit as asked, it builds intermediate
  geometry so it does: suppresses the hole in the way, blends, and restores it;
  trims what is in the way; rides a too-short wall's top edge (a cliff edge);
  or rolls over a face too narrow for it (a chamfer, a stair's treads) onto
  what lies past it, as a real rolling ball would.
  When nothing exact works, the panel offers validated alternatives (a full
  round across a narrow face, the radius fitted to the room there is, the
  sliver removed) with a preview, and *Apply* stores your choice.
- **Real validation.** Validity, solid count, a volume change sized to the
  fillets asked for, degenerate faces and the boolean self-intersection check.
  Never trusts the success flag: a 9 mm fillet through a 1 mm wall passes
  `isValid()` and is still caught.
- **Strategy search.** All at once, then by tangency chain, largest radius
  first, deferring equal-radius neighbours
  ([#1701](https://github.com/Open-Cascade-SAS/OCCT/issues/1701)), merged faces,
  smallest first, and finally built from surfaces. The first result that
  validates wins.
- **Crash isolation.** A blend near the limit is solved in a separate FreeCAD
  process. If OCCT crashes, that process dies, not your session, and the search
  carries on.
- **Beyond stock.** A radius that varies along an edge through any number of
  points, and a curvature-continuous (G2) cross-section, built from surfaces.
  On straight edges between flat faces, and curved edges whose faces run
  straight across them (rims, roots, outlines). Where such blends meet at a
  corner, a patch tangent to all of them closes it, when each is constant
  there, of any sizes, or follows a law into it (a G2 box, every edge at 1, 2
  and 3; a box whose every edge runs from 1 to 2), curved edges included (a
  law round a half cylinder's arcs, into its flat and the seams down it).
- **Edits upstream survive.** A plain fillet is written as a native
  `Part::Fillet`. Anything more is an *AdvancedBlend*, which re-solves on
  recompute and keeps its edges when an upstream change renumbers them, and
  when one splits an edge in two, where `Part::Fillet` errors. Opened without
  this addon, its shape is still there.

## Benchmark

`corpus/` is the measurement, built before the tool, so progress is a measured
change against a baseline rather than a claim:

```bash
python -I corpus/run.py
```

108 cases, including upstream reports' own models, faceted parts (polygon
pads, arches and roofs of flats) and 35 requests that do not fit as asked. Each is run twice, as a
stock `Part::Fillet` and through this tool, each in its own process, and both
are judged by the same independent checks. On FreeCAD 26.3 and 1.1.1:

| | |
|---|---|
| stock results that are silently invalid | 14 |
| of those, caught by this tool (refused, or built right) | 14 |
| stock crashes in the kernel (#1822; #1808 too on 1.1.1) | 1 (2 on 1.1.1) |
| ... crashes here | 0 |
| cases stock builds correctly that this refuses | 0 |
| radius laws and G2 sections built (stock cannot express them) | 20 of 21 |
| requests that do not fit: built exactly (a bridge, or swept) | 15 of 35 |
| ... offered a validated alternative instead | 18 of 35 |
| invalid results returned, or suggested | 0 |

The full table is in [`corpus/RESULTS.md`](corpus/RESULTS.md).

> The corpus earned its keep immediately. The first draft of the feasibility
> bound used the edge's own length and the part's bounding box, and refused three
> cases stock handles fine. A fillet expands *perpendicular* to its edge, so the
> adjacent edges are the constraint — a 2 mm fillet on the 1.5 mm-long corner edge
> of a thin plate is perfectly legitimate. The benchmark caught that on its first
> run.

### Chamfers

Made with the panel (above) by OCCT's chamfer, in the same strategies as
fillets, and from cross-sections (a triangle each) where OCCT cannot: a
distance that varies along the edge, and where its chamfer fails. Where
chamfers meet at a corner, at any angle, straight edges or arcs, outward or
inward (an L's top), their wedges are cut together, a mitre (inside
corners filled, a mitre too; where an inside chamfer's square end, at one
distance, meets the end face's two chamfered edges, alike, stock's corner,
face for face; other corners of outside and inside chamfers are refused),
and so are a smooth run's (a rounded slab's top), which stock cannot chamfer. A
seam between faces that meet flat has nothing to cut and is left out; split
faces are merged first, as for fillets. A chamfer
that would run off its face at a sharp edge, across a sliver or into another
chamfer is refused rather than built past it; a hole in the face it cuts
through. Of the bridges, those that change the part (R1, R2, rejoining an
edge a hole splits) take chamfers too; the cliff and rolling across ride a
ball's arc and are fillets' only. The pre-flight and validator
know chamfers (`geometry.Chamfer`), and their baseline was measured first,
as the fillets' was:

```bash
python -I corpus/run.py --chamfer
```

Every case as a stock `Part::Chamfer`, its distance the case's radius, beside
stock's fillet of the same edges (`corpus/CHAMFER-RESULTS.md`). On 26.3, of
the 86 a chamfer can express: 38 valid, 11 silently invalid (10 on 1.1.1), 37
failed. They fail where the fillet builds on 13: tangent chains, shallow
creases, a pipe cross. This tool's checks catch all 11 bad ones (10 on 1.1.1),
and neither refuse nor reject any good one.

The last column is the chamfer this tool makes, judged as its fillets are. A
radius law or taper becomes a chamfer whose distance follows it, which stock
cannot express. A case that does not fit as asked is judged by labels of its
own where a chamfer differs from a fillet (`CHAMFER_LABELS` in
`corpus/cases.py`): a chamfer reaches its full distance onto each face, so
it may overflow where a fillet fits, and its answer to a cliff is the flat
across the narrow face, not R3. On 26.3: 73 valid, among them 11 stock
failures and 4 of stock's invalid chamfers, and 19 of the 21 varying ones
(refused: a law that does not close round a circle, and one round a half
cylinder, whose seams a chamfer cannot follow yet). Of the 37 that
do not fit as asked, 10 built exactly and 25 offered a right suggestion. No
false refusals, wrong treatments, invalid results or suggestions, or
crashes; the run fails if any appears. The same on 1.1.1, but for
`box-tiny-radius`, which stock chamfers validly there.

## Demo

Two files, before and after, from the corpus's cases:

- `demo/AdvancedBlend-fillet-demo.FCStd`: 33 cases as fillets, in three
  sections: radius laws and G2 sections (stock cannot express them), parts
  where stock FreeCAD fails or returns an invalid solid and this tool builds
  the blend as asked, and parts where it offers a change to the part instead
  (accepted in the file).
- `demo/AdvancedBlend-chamfer-demo.FCStd`: 34 cases as chamfers, the same
  three sections: chamfers that vary along the edge, chamfers stock fails
  or makes invalid (a rounded slab's top, holes by the edge, split faces),
  and chamfers that do not fit, with the suggestion accepted (a flat across
  the narrow face, a ridge, the distance eased).

Each case is one row, left to right:

- **grey**: the part, with the edges asked for in **red**;
- **pink**: stock FreeCAD's Part Fillet (or Part Chamfer), where it builds
  anything at all (one that fails is in the tree; recompute it to see its
  error);
- **green**: this tool's result, built as asked, or **amber** where a
  suggestion was accepted.

Each result is the feature the panel writes (an AdvancedBlend, or a plain
Part Fillet or Part Chamfer where one does), so double-click it to open the
panel and change it. The short label over each object is spelled out in
full in the tree. With the addon not installed the shapes still show, as
stored.

Some stock results are not shown: in the fillet file, one
(`occt-1822-oversized`) crashes the geometry kernel, and one (`rib-top`) is
an invalid solid that hangs FreeCAD 26.3 when it is drawn; in both, an
invalid one that spikes far past its part is built but hidden. To rebuild
the files, run `demo/make_demo.py` as a macro (about a minute each), or
headless, one at a time, without colours:

```bash
python -I demo/make_demo.py demo/AdvancedBlend-fillet-demo.FCStd
python -I demo/make_demo.py --chamfer demo/AdvancedBlend-chamfer-demo.FCStd
```

## Roadmap

| Phase | Scope |
|---|---|
| B0 | Benchmark corpus ✔ |
| B1 | Pre-flight, validation, strategy solver, crash isolation, the panel, toponaming edge refs ✔ |
| B2 | Surface-built blends: radius laws and G2 ✔; corner patches, even, uneven or under a law ✔; curved edges between faces straight across them (rims, roots, outlines) ✔; curved edges at a corner ✔; face-to-face between flat faces, about an axis (spheres and tori too), or running one way, laws too ✔ (other curved faces to come) |
| B2b | Bridges: diagnosis, suppress/restore, cliff, full round, fit radius ✔; curved faces to come |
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

Copyright (C) 2026 Shreve. LGPL-2.1-or-later, the same as FreeCAD: you may
redistribute and modify it under the terms of the GNU Lesser General Public
License, version 2.1 or (at your option) any later version. The full text is
in [`LICENSE`](LICENSE); each source file says so in an SPDX line.

# Corpus results

Written by `python -I corpus/run.py --write` against FreeCAD 26.3.0, in 31 s.
Stock is a `Part::Fillet` feature; both columns are judged by
`corpus/oracle.py` (BRepCheck, one solid, positive volume, BOP check).

| | |
|---|---|
| cases | 60 |
| stock silently invalid | 8 |
| stock crashed | 0 |
| stock failed loudly | 7 |
| bad stock results caught | 8 |
| bad stock results rescued | 0 |
| stock failures rescued | 0 |
| beyond stock, built | 4 |
| beyond stock, refused | 2 |
| false refusals | 0 |
| returned invalid | 0 |
| crashed | 0 |
| worker errors | 0 |

```
case                               stock FreeCAD       freecad-blend
---------------------------------  ------------------  ------------------------------
box-single-edge-small              valid               valid (all_at_once)
box-all-edges-modest               valid               valid (all_at_once)
box-all-edges-oversized            SILENTLY-INVALID    refused up front
box-all-edges-at-limit             valid               valid (all_at_once)
box-all-edges-equal-adjacent       valid               valid (all_at_once)
box-corner-three-radii             valid               valid (all_at_once)
box-all-edges-mixed-radii          valid               valid (all_at_once)
box-tiny-radius                    valid               valid (all_at_once)
filleted-box-all-edges             valid               valid (all_at_once)
chamfered-box-all-edges            valid               valid (all_at_once)
thin-plate-edges                   valid               valid (all_at_once)
thin-plate-corners-past-thickness  valid               valid (all_at_once)
rib-root                           failed              refused after 5 tries
rib-top                            SILENTLY-INVALID    refused up front
shell-rim                          valid               valid (all_at_once)
shell-rim-oversized                failed              refused after 5 tries
shell-outer                        valid               valid (all_at_once)
shell-outer-through-wall           SILENTLY-INVALID    refused after 4 tries
shell-outer-oversized              SILENTLY-INVALID    refused up front
shell-inner                        valid               valid (all_at_once)
shell-all-edges-2mm                valid               valid (all_at_once)
shell-all-edges-2mm-half-wall      failed              refused after 5 tries
shell-all-edges-4mm-oversized      SILENTLY-INVALID    refused after 5 tries
shell-outward-all-edges            SILENTLY-INVALID    refused after 5 tries
plate-hole-top-edges               valid               valid (all_at_once)
plate-hole-near-edge               failed              refused after 5 tries
pocket-floor                       valid               valid (all_at_once)
pocket-floor-oversized             failed              refused up front
sphere-pocket                      valid               valid (all_at_once)
sphere-pocket-large                valid               valid (all_at_once)
boss-root                          valid               valid (all_at_once)
boss-root-oversized                SILENTLY-INVALID    refused after 1 try
l-bracket-inner-corner             valid               valid (all_at_once)
l-bracket-large                    valid               valid (all_at_once)
l-bracket-unsplit                  valid               valid (all_at_once)
coplanar-boxes-unsplit             valid               valid (all_at_once)
step-sliver                        failed              refused up front
step-sliver-all-edges              failed              refused up front
pipe-cross                         valid               valid (all_at_once)
pipe-tee                           valid               valid (all_at_once)
pipe-tee-equal                     valid               valid (all_at_once)
boss-on-drum                       valid               valid (all_at_once)
cylinder-rim                       valid               valid (all_at_once)
cylinder-rim-near-radius           valid               valid (all_at_once)
cone-point                         valid               valid (all_at_once)
cone-frustum                       valid               valid (all_at_once)
star-points                        valid               valid (all_at_once)
star-all-edges                     valid               valid (all_at_once)
spline-slab                        valid               valid (all_at_once)
rounded-slab-top                   valid               valid (all_at_once)
rounded-slab-top-smaller           valid               valid (all_at_once)
rounded-slab-top-growing           valid               valid (all_at_once)
law-bulge                          n/a                 valid (surface_built)
law-ramp-concave                   n/a                 valid (surface_built)
g2-constant                        n/a                 valid (surface_built)
g2-law-l-bracket                   n/a                 valid (surface_built)
law-on-a-circle                    n/a                 refused after 1 try
law-at-a-corner                    n/a                 refused after 1 try
sewn-half-cylinders                valid               valid (all_at_once)
sewn-half-cylinders-tilted         SILENTLY-INVALID    refused after 1 try
```

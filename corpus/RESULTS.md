# Corpus results

Written by `python -I corpus/run.py --write` against FreeCAD 26.3.0, in 84 s.
Stock is a `Part::Fillet` feature; both columns are judged by
`corpus/oracle.py` (BRepCheck, one solid, positive volume, BOP check).

| | |
|---|---|
| cases | 108 |
| stock silently invalid | 14 |
| stock crashed | 1 |
| stock failed loudly | 22 |
| bad stock results caught | 10 |
| bad stock results rescued | 5 |
| stock failures rescued | 11 |
| beyond stock, built | 20 |
| beyond stock, refused | 1 |
| false refusals | 0 |
| overflow cases | 35 |
| overflow rescued | 15 |
| overflow offered a suggestion | 18 |
| wrong treatment | 0 |
| returned invalid | 0 |
| suggested invalid | 0 |
| crashed | 0 |
| worker errors | 0 |

```
case                               stock FreeCAD       freecad-blend
---------------------------------  ------------------  ----------------------------------
box-single-edge-small              valid               valid (all_at_once)
box-all-edges-modest               valid               valid (all_at_once)
box-all-edges-oversized            SILENTLY-INVALID    suggested (R5)
box-all-edges-at-limit             valid               valid (all_at_once)
box-all-edges-equal-adjacent       valid               valid (all_at_once)
box-corner-three-radii             valid               valid (all_at_once)
box-all-edges-mixed-radii          valid               valid (all_at_once)
box-tiny-radius                    valid               valid (all_at_once)
filleted-box-all-edges             valid               valid (all_at_once)
chamfered-box-all-edges            valid               valid (all_at_once)
thin-plate-edges                   valid               valid (all_at_once)
thin-plate-corners-past-thickness  valid               valid (all_at_once)
rib-root                           valid               valid (all_at_once)
rib-root-meets-plate-edge          failed              refused after 5 tries
rib-top                            SILENTLY-INVALID    suggested (R4, R5)
shell-rim                          valid               valid (all_at_once)
shell-rim-oversized                failed              suggested (R5)
shell-outer                        valid               valid (all_at_once)
shell-outer-through-wall           SILENTLY-INVALID    suggested (R5)
shell-outer-oversized              SILENTLY-INVALID    suggested (R5)
shell-inner                        valid               valid (all_at_once)
shell-all-edges-2mm                valid               valid (all_at_once)
shell-all-edges-2mm-half-wall      failed              suggested (R5)
shell-all-edges-4mm-oversized      SILENTLY-INVALID    suggested (R5)
shell-outward-all-edges            SILENTLY-INVALID    refused after 5 tries
plate-hole-top-edges               valid               valid (all_at_once)
plate-hole-near-edge               failed              suggested (R1, R5)
pocket-floor                       valid               valid (all_at_once)
pocket-floor-oversized             failed              suggested (R5)
sphere-pocket                      valid               valid (all_at_once)
sphere-pocket-large                valid               valid (all_at_once)
boss-root                          valid               valid (all_at_once)
boss-root-oversized                SILENTLY-INVALID    valid (surface_built)
l-bracket-inner-corner             valid               valid (all_at_once)
l-bracket-large                    valid               valid (all_at_once)
l-bracket-unsplit                  valid               valid (all_at_once)
coplanar-boxes-unsplit             valid               valid (all_at_once)
step-sliver                        failed              valid (bridge_across)
step-sliver-all-edges              failed              suggested (R1)
pipe-cross                         valid               valid (all_at_once)
pipe-tee                           valid               valid (all_at_once)
pipe-tee-equal                     valid               valid (all_at_once)
boss-on-drum                       valid               valid (all_at_once)
cylinder-rim                       valid               valid (all_at_once)
cylinder-rim-near-radius           valid               valid (all_at_once)
d-prism-all-edges                  valid               valid (all_at_once)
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
g2-box-all-edges                   n/a                 valid (surface_built)
g2-box-mixed-radii                 n/a                 valid (surface_built)
g2-law-l-bracket                   n/a                 valid (surface_built)
law-on-a-circle                    n/a                 valid (surface_built)
law-on-a-circle-not-closing        n/a                 refused after 1 try
law-on-a-spline-outline            n/a                 valid (surface_built)
law-on-a-wavy-wall                 n/a                 valid (surface_built)
g2-spline-foot-into-bosses         n/a                 valid (surface_built)
law-at-leaning-walls               n/a                 valid (surface_built)
law-into-a-boss                    n/a                 valid (surface_built)
g2-corner-into-a-boss              n/a                 valid (surface_built)
law-into-a-rounded-upright         n/a                 valid (surface_built)
top-into-a-tangent-boss            SILENTLY-INVALID    valid (surface_built)
g2-on-a-three-walled-point         n/a                 valid (surface_built)
law-into-a-three-walled-dent       n/a                 valid (surface_built)
g2-boss-root                       n/a                 valid (surface_built)
law-at-a-corner                    n/a                 valid (surface_built)
law-round-a-d                      n/a                 valid (surface_built)
blind-hole-near-edge               failed              suggested (R1, R5)
slot-near-edge                     failed              valid (surface_built)
boss-near-edge                     failed              valid (surface_built)
hole-near-corner                   SILENTLY-INVALID    valid (bridge_r1)
hole-through-edge                  failed              valid (rejoined)
hole-through-wall-foot             failed              valid (rejoined)
hole-by-a-wall-foot                failed              valid (bridge_r1)
hole-by-a-boss-root                SILENTLY-INVALID    valid (bridge_r1)
law-through-a-hole                 n/a                 valid (rejoined)
step-0.2                           failed              valid (bridge_across)
wall-foot-oversized                failed              valid (bridge_r3)
pocket-one-floor-edge-oversized    failed              valid (bridge_r3)
tapered-rib-top                    SILENTLY-INVALID    suggested (R4, R5)
rib-top-2mm                        SILENTLY-INVALID    suggested (R4, R5)
slot-floor-overlap                 failed              suggested (R4, R5)
plate-front-overlap                failed              suggested (R4, R5)
rounded-slab-top-oversized         valid               valid (all_at_once)
polygon-top-outline                valid               valid (all_at_once)
polygon-top-outline-large          valid               valid (all_at_once)
polygon48-top-outline              valid               valid (all_at_once)
polygon-uprights                   valid               valid (all_at_once)
faceted-arch-creases               valid               valid (all_at_once)
faceted-arch-one-crease            valid               valid (all_at_once)
faceted-arch-creases-oversized     failed              suggested (R5)
roof-eave                          valid               valid (all_at_once)
chamfer-lower-edge-oversized       failed              valid (bridge_across)
wall-foot-on-stairs                failed              valid (bridge_across)
sewn-half-cylinders                valid               valid (all_at_once)
sewn-half-cylinders-tilted         SILENTLY-INVALID    refused after 1 try
occt-1808-all-edges                failed              suggested (R5)
occt-1822-oversized                CRASH               suggested (R4, R5)
occt-1701-equal-radius             SILENTLY-INVALID    valid (surface_built)
occt-1701-near-radius              valid               valid (all_at_once)
```

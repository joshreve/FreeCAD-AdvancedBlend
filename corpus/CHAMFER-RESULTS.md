# Corpus results: chamfers

Written by `python -I corpus/run.py --chamfer --write` against FreeCAD 26.3.0, in 99 s.
Every case as a stock `Part::Chamfer`, its distance the case's radius,
beside a stock `Part::Fillet` of the same edges; both judged by
`corpus/oracle.py`. The baseline for chamfers: this tool does not make
them yet.

| | |
|---|---|
| cases | 105 |
| stock chamfer valid | 38 |
| stock chamfer silently invalid | 11 |
| stock chamfer crashed | 0 |
| stock chamfer failed loudly | 37 |
| not expressible (a law) | 19 |
| fillet valid, chamfer not | 13 |
| chamfer valid, fillet not | 2 |
| worker errors | 0 |

```
case                               stock fillet        stock chamfer
---------------------------------  ------------------  ------------------
box-single-edge-small              valid               valid
box-all-edges-modest               valid               valid
box-all-edges-oversized            SILENTLY-INVALID    failed
box-all-edges-at-limit             valid               valid
box-all-edges-equal-adjacent       valid               valid
box-corner-three-radii             valid               valid
box-all-edges-mixed-radii          valid               valid
box-tiny-radius                    valid               SILENTLY-INVALID
filleted-box-all-edges             valid               failed
chamfered-box-all-edges            valid               valid
thin-plate-edges                   valid               valid
thin-plate-corners-past-thickness  valid               valid
rib-root                           valid               valid
rib-root-meets-plate-edge          failed              valid
rib-top                            SILENTLY-INVALID    failed
shell-rim                          valid               valid
shell-rim-oversized                failed              failed
shell-outer                        valid               SILENTLY-INVALID
shell-outer-through-wall           SILENTLY-INVALID    SILENTLY-INVALID
shell-outer-oversized              SILENTLY-INVALID    failed
shell-inner                        valid               valid
shell-all-edges-2mm                valid               valid
shell-all-edges-2mm-half-wall      failed              failed
shell-all-edges-4mm-oversized      SILENTLY-INVALID    failed
shell-outward-all-edges            SILENTLY-INVALID    SILENTLY-INVALID
plate-hole-top-edges               valid               valid
plate-hole-near-edge               failed              failed
pocket-floor                       valid               valid
pocket-floor-oversized             failed              failed
sphere-pocket                      valid               valid
sphere-pocket-large                valid               failed
boss-root                          valid               valid
boss-root-oversized                SILENTLY-INVALID    SILENTLY-INVALID
l-bracket-inner-corner             valid               valid
l-bracket-large                    valid               valid
l-bracket-unsplit                  valid               failed
coplanar-boxes-unsplit             valid               valid
step-sliver                        failed              failed
step-sliver-all-edges              failed              failed
pipe-cross                         valid               SILENTLY-INVALID
pipe-tee                           valid               valid
pipe-tee-equal                     valid               failed
boss-on-drum                       valid               valid
cylinder-rim                       valid               valid
cylinder-rim-near-radius           valid               valid
cone-point                         valid               valid
cone-frustum                       valid               valid
star-points                        valid               valid
star-all-edges                     valid               valid
spline-slab                        valid               valid
rounded-slab-top                   valid               failed
rounded-slab-top-smaller           valid               valid
rounded-slab-top-growing           valid               valid
law-bulge                          n/a                 n/a
law-ramp-concave                   n/a                 n/a
g2-constant                        n/a                 n/a
g2-box-all-edges                   n/a                 n/a
g2-law-l-bracket                   n/a                 n/a
law-on-a-circle                    n/a                 n/a
law-on-a-circle-not-closing        n/a                 n/a
law-on-a-spline-outline            n/a                 n/a
law-on-a-wavy-wall                 n/a                 n/a
g2-spline-foot-into-bosses         n/a                 n/a
law-at-leaning-walls               n/a                 n/a
law-into-a-boss                    n/a                 n/a
g2-corner-into-a-boss              n/a                 n/a
law-into-a-rounded-upright         n/a                 n/a
top-into-a-tangent-boss            SILENTLY-INVALID    SILENTLY-INVALID
g2-on-a-three-walled-point         n/a                 n/a
law-into-a-three-walled-dent       n/a                 n/a
g2-boss-root                       n/a                 n/a
law-at-a-corner                    n/a                 n/a
blind-hole-near-edge               failed              failed
slot-near-edge                     failed              failed
boss-near-edge                     failed              failed
hole-near-corner                   SILENTLY-INVALID    failed
hole-through-edge                  failed              failed
hole-through-wall-foot             failed              failed
hole-by-a-wall-foot                failed              failed
hole-by-a-boss-root                SILENTLY-INVALID    SILENTLY-INVALID
law-through-a-hole                 n/a                 n/a
step-0.2                           failed              failed
wall-foot-oversized                failed              failed
pocket-one-floor-edge-oversized    failed              failed
tapered-rib-top                    SILENTLY-INVALID    failed
rib-top-2mm                        SILENTLY-INVALID    failed
slot-floor-overlap                 failed              failed
plate-front-overlap                failed              failed
rounded-slab-top-oversized         valid               SILENTLY-INVALID
polygon-top-outline                valid               valid
polygon-top-outline-large          valid               valid
polygon48-top-outline              valid               valid
polygon-uprights                   valid               failed
faceted-arch-creases               valid               failed
faceted-arch-one-crease            valid               failed
faceted-arch-creases-oversized     failed              failed
roof-eave                          valid               valid
chamfer-lower-edge-oversized       failed              failed
wall-foot-on-stairs                failed              failed
sewn-half-cylinders                valid               SILENTLY-INVALID
sewn-half-cylinders-tilted         SILENTLY-INVALID    SILENTLY-INVALID
occt-1808-all-edges                failed              failed
occt-1822-oversized                CRASH               failed
occt-1701-equal-radius             SILENTLY-INVALID    valid
occt-1701-near-radius              valid               valid
```

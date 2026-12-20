# Corpus results: chamfers

Written by `python -I corpus/run.py --chamfer --write` against FreeCAD 26.3.0, in 372 s.
Every case as a stock `Part::Chamfer`, its distance the case's radius,
beside a stock `Part::Fillet` of the same edges; both judged by
`corpus/oracle.py`. The baseline for chamfers: this tool does not make
them yet. *freecad-blend checks* is what its pre-flight and validator
make of each: refused up front, or stock's result accepted or rejected.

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
| bad stock chamfers caught (refused or rejected) | 11 |
| bad stock chamfers accepted | 0 |
| good stock chamfers refused up front | 0 |
| good stock chamfers rejected | 0 |
| worker errors | 0 |

```
case                               stock fillet        stock chamfer       freecad-blend checks
---------------------------------  ------------------  ------------------  --------------------
box-single-edge-small              valid               valid               accepted
box-all-edges-modest               valid               valid               accepted
box-all-edges-oversized            SILENTLY-INVALID    failed              refused
box-all-edges-at-limit             valid               valid               accepted
box-all-edges-equal-adjacent       valid               valid               accepted
box-corner-three-radii             valid               valid               accepted
box-all-edges-mixed-radii          valid               valid               accepted
box-tiny-radius                    valid               SILENTLY-INVALID    rejected
filleted-box-all-edges             valid               failed              no result
chamfered-box-all-edges            valid               valid               accepted
thin-plate-edges                   valid               valid               accepted
thin-plate-corners-past-thickness  valid               valid               accepted
rib-root                           valid               valid               accepted
rib-root-meets-plate-edge          failed              valid               accepted
rib-top                            SILENTLY-INVALID    failed              refused
shell-rim                          valid               valid               accepted
shell-rim-oversized                failed              failed              no result
shell-outer                        valid               SILENTLY-INVALID    rejected
shell-outer-through-wall           SILENTLY-INVALID    SILENTLY-INVALID    rejected
shell-outer-oversized              SILENTLY-INVALID    failed              refused
shell-inner                        valid               valid               accepted
shell-all-edges-2mm                valid               valid               accepted
shell-all-edges-2mm-half-wall      failed              failed              no result
shell-all-edges-4mm-oversized      SILENTLY-INVALID    failed              no result
shell-outward-all-edges            SILENTLY-INVALID    SILENTLY-INVALID    rejected
plate-hole-top-edges               valid               valid               accepted
plate-hole-near-edge               failed              failed              no result
pocket-floor                       valid               valid               accepted
pocket-floor-oversized             failed              failed              refused
sphere-pocket                      valid               valid               accepted
sphere-pocket-large                valid               failed              no result
boss-root                          valid               valid               accepted
boss-root-oversized                SILENTLY-INVALID    SILENTLY-INVALID    rejected
l-bracket-inner-corner             valid               valid               accepted
l-bracket-large                    valid               valid               accepted
l-bracket-unsplit                  valid               failed              no result
coplanar-boxes-unsplit             valid               valid               accepted
step-sliver                        failed              failed              refused
step-sliver-all-edges              failed              failed              refused
pipe-cross                         valid               SILENTLY-INVALID    rejected
pipe-tee                           valid               valid               accepted
pipe-tee-equal                     valid               failed              no result
boss-on-drum                       valid               valid               accepted
cylinder-rim                       valid               valid               accepted
cylinder-rim-near-radius           valid               valid               accepted
cone-point                         valid               valid               accepted
cone-frustum                       valid               valid               accepted
star-points                        valid               valid               accepted
star-all-edges                     valid               valid               accepted
spline-slab                        valid               valid               accepted
rounded-slab-top                   valid               failed              no result
rounded-slab-top-smaller           valid               valid               accepted
rounded-slab-top-growing           valid               valid               accepted
law-bulge                          n/a                 n/a                 n/a
law-ramp-concave                   n/a                 n/a                 n/a
g2-constant                        n/a                 n/a                 n/a
g2-box-all-edges                   n/a                 n/a                 n/a
g2-law-l-bracket                   n/a                 n/a                 n/a
law-on-a-circle                    n/a                 n/a                 n/a
law-on-a-circle-not-closing        n/a                 n/a                 n/a
law-on-a-spline-outline            n/a                 n/a                 n/a
law-on-a-wavy-wall                 n/a                 n/a                 n/a
g2-spline-foot-into-bosses         n/a                 n/a                 n/a
law-at-leaning-walls               n/a                 n/a                 n/a
law-into-a-boss                    n/a                 n/a                 n/a
g2-corner-into-a-boss              n/a                 n/a                 n/a
law-into-a-rounded-upright         n/a                 n/a                 n/a
top-into-a-tangent-boss            SILENTLY-INVALID    SILENTLY-INVALID    rejected
g2-on-a-three-walled-point         n/a                 n/a                 n/a
law-into-a-three-walled-dent       n/a                 n/a                 n/a
g2-boss-root                       n/a                 n/a                 n/a
law-at-a-corner                    n/a                 n/a                 n/a
blind-hole-near-edge               failed              failed              no result
slot-near-edge                     failed              failed              no result
boss-near-edge                     failed              failed              no result
hole-near-corner                   SILENTLY-INVALID    failed              no result
hole-through-edge                  failed              failed              no result
hole-through-wall-foot             failed              failed              no result
hole-by-a-wall-foot                failed              failed              no result
hole-by-a-boss-root                SILENTLY-INVALID    SILENTLY-INVALID    rejected
law-through-a-hole                 n/a                 n/a                 n/a
step-0.2                           failed              failed              refused
wall-foot-oversized                failed              failed              refused
pocket-one-floor-edge-oversized    failed              failed              refused
tapered-rib-top                    SILENTLY-INVALID    failed              refused
rib-top-2mm                        SILENTLY-INVALID    failed              refused
slot-floor-overlap                 failed              failed              refused
plate-front-overlap                failed              failed              refused
rounded-slab-top-oversized         valid               SILENTLY-INVALID    rejected
polygon-top-outline                valid               valid               accepted
polygon-top-outline-large          valid               valid               accepted
polygon48-top-outline              valid               valid               accepted
polygon-uprights                   valid               failed              refused
faceted-arch-creases               valid               failed              refused
faceted-arch-one-crease            valid               failed              no result
faceted-arch-creases-oversized     failed              failed              refused
roof-eave                          valid               valid               accepted
chamfer-lower-edge-oversized       failed              failed              refused
wall-foot-on-stairs                failed              failed              refused
sewn-half-cylinders                valid               SILENTLY-INVALID    rejected
sewn-half-cylinders-tilted         SILENTLY-INVALID    SILENTLY-INVALID    rejected
occt-1808-all-edges                failed              failed              no result
occt-1822-oversized                CRASH               failed              refused
occt-1701-equal-radius             SILENTLY-INVALID    valid               accepted
occt-1701-near-radius              valid               valid               accepted
```

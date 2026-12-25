# Corpus results: chamfers

Written by `python -I corpus/run.py --chamfer --write` against FreeCAD 26.3.0, in 147 s.
Every case as a stock `Part::Chamfer`, its distance the case's radius,
beside a stock `Part::Fillet` of the same edges; both judged by
`corpus/oracle.py`. *checks* is what this tool's pre-flight and
validator make of stock's chamfer: refused up front, or its result
accepted or rejected. *freecad-blend chamfer* is the chamfer this tool
makes, judged as its fillets are: a radius law or taper is a chamfer
whose distance follows it (stock has none), and a case that does not
fit as asked is judged by its chamfer labels (`Case.labels`).

| | |
|---|---|
| cases | 108 |
| stock chamfer valid | 39 |
| stock chamfer silently invalid | 11 |
| stock chamfer crashed | 0 |
| stock chamfer failed loudly | 37 |
| not expressible (a law) | 21 |
| fillet valid, chamfer not | 13 |
| chamfer valid, fillet not | 2 |
| bad stock chamfers caught (refused or rejected) | 11 |
| bad stock chamfers accepted | 0 |
| good stock chamfers refused up front | 0 |
| good stock chamfers rejected | 0 |
| made: valid | 73 |
| made: stock failures rescued | 11 |
| made: bad stock chamfers rescued | 4 |
| made: bad stock chamfers caught | 7 |
| made: beyond stock (varying), built | 19 |
| made: beyond stock (varying), refused | 2 |
| made: false refusals | 0 |
| made: overflow cases | 37 |
| made: overflow rescued | 10 |
| made: overflow offered a suggestion | 25 |
| made: wrong treatment | 0 |
| made: returned invalid | 0 |
| made: suggested invalid | 0 |
| made: crashed | 0 |
| worker errors | 0 |

```
case                               stock fillet        stock chamfer       checks      freecad-blend chamfer
---------------------------------  ------------------  ------------------  ----------  ------------------------------
box-single-edge-small              valid               valid               accepted    valid (all_at_once)
box-all-edges-modest               valid               valid               accepted    valid (all_at_once)
box-all-edges-oversized            SILENTLY-INVALID    failed              refused     suggested (R5)
box-all-edges-at-limit             valid               valid               accepted    valid (all_at_once)
box-all-edges-equal-adjacent       valid               valid               accepted    valid (all_at_once)
box-corner-three-radii             valid               valid               accepted    valid (all_at_once)
box-all-edges-mixed-radii          valid               valid               accepted    valid (all_at_once)
box-tiny-radius                    valid               SILENTLY-INVALID    rejected    valid (surface_built)
filleted-box-all-edges             valid               failed              no result   valid (surface_built)
chamfered-box-all-edges            valid               valid               accepted    valid (all_at_once)
thin-plate-edges                   valid               valid               accepted    valid (all_at_once)
thin-plate-corners-past-thickness  valid               valid               accepted    valid (all_at_once)
rib-root                           valid               valid               accepted    valid (all_at_once)
rib-root-meets-plate-edge          failed              valid               accepted    valid (all_at_once)
rib-top                            SILENTLY-INVALID    failed              refused     suggested (R4, R5)
shell-rim                          valid               valid               accepted    valid (all_at_once)
shell-rim-oversized                failed              failed              no result   suggested (R4, R5)
shell-outer                        valid               SILENTLY-INVALID    rejected    refused after 5 tries; offered R5
shell-outer-through-wall           SILENTLY-INVALID    SILENTLY-INVALID    rejected    refused after 5 tries
shell-outer-oversized              SILENTLY-INVALID    failed              refused     refused up front
shell-inner                        valid               valid               accepted    valid (all_at_once)
shell-all-edges-2mm                valid               valid               accepted    valid (all_at_once)
shell-all-edges-2mm-half-wall      failed              failed              no result   suggested (R4, R5)
shell-all-edges-4mm-oversized      SILENTLY-INVALID    failed              no result   suggested (R4, R5)
shell-outward-all-edges            SILENTLY-INVALID    SILENTLY-INVALID    rejected    valid (surface_built)
plate-hole-top-edges               valid               valid               accepted    valid (all_at_once)
plate-hole-near-edge               failed              failed              no result   valid (bridge_r1)
pocket-floor                       valid               valid               accepted    valid (all_at_once)
pocket-floor-oversized             failed              failed              refused     suggested (R4, R5)
sphere-pocket                      valid               valid               accepted    valid (all_at_once)
sphere-pocket-large                valid               failed              no result   refused after 4 tries; offered R5
boss-root                          valid               valid               accepted    valid (all_at_once)
boss-root-oversized                SILENTLY-INVALID    SILENTLY-INVALID    rejected    suggested (R5)
l-bracket-inner-corner             valid               valid               accepted    valid (all_at_once)
l-bracket-large                    valid               valid               accepted    valid (all_at_once)
l-bracket-unsplit                  valid               failed              no result   valid (pre_healed)
coplanar-boxes-unsplit             valid               valid               accepted    valid (all_at_once)
step-sliver                        failed              failed              refused     suggested (R1, R4)
step-sliver-all-edges              failed              failed              refused     suggested (R1)
pipe-cross                         valid               SILENTLY-INVALID    rejected    refused after 4 tries
pipe-tee                           valid               valid               accepted    valid (all_at_once)
pipe-tee-equal                     valid               failed              no result   refused after 4 tries
boss-on-drum                       valid               valid               accepted    valid (all_at_once)
cylinder-rim                       valid               valid               accepted    valid (all_at_once)
cylinder-rim-near-radius           valid               valid               accepted    valid (all_at_once)
d-prism-all-edges                  valid               valid               accepted    valid (all_at_once)
cone-point                         valid               valid               accepted    valid (all_at_once)
cone-frustum                       valid               valid               accepted    valid (all_at_once)
star-points                        valid               valid               accepted    valid (all_at_once)
star-all-edges                     valid               valid               accepted    valid (all_at_once)
spline-slab                        valid               valid               accepted    valid (all_at_once)
rounded-slab-top                   valid               failed              no result   valid (surface_built)
rounded-slab-top-smaller           valid               valid               accepted    valid (all_at_once)
rounded-slab-top-growing           valid               valid               accepted    valid (all_at_once)
law-bulge                          n/a                 n/a                 n/a         valid (surface_built)
law-ramp-concave                   n/a                 n/a                 n/a         valid (surface_built)
g2-constant                        n/a                 n/a                 n/a         valid (all_at_once)
g2-box-all-edges                   n/a                 n/a                 n/a         valid (all_at_once)
g2-box-mixed-radii                 n/a                 n/a                 n/a         valid (all_at_once)
g2-law-l-bracket                   n/a                 n/a                 n/a         valid (surface_built)
law-on-a-circle                    n/a                 n/a                 n/a         valid (surface_built)
law-on-a-circle-not-closing        n/a                 n/a                 n/a         refused after 1 try
law-on-a-spline-outline            n/a                 n/a                 n/a         valid (surface_built)
law-on-a-wavy-wall                 n/a                 n/a                 n/a         valid (surface_built)
g2-spline-foot-into-bosses         n/a                 n/a                 n/a         valid (surface_built)
law-at-leaning-walls               n/a                 n/a                 n/a         valid (surface_built)
law-into-a-boss                    n/a                 n/a                 n/a         valid (surface_built)
g2-corner-into-a-boss              n/a                 n/a                 n/a         valid (all_at_once)
law-into-a-rounded-upright         n/a                 n/a                 n/a         valid (surface_built)
top-into-a-tangent-boss            SILENTLY-INVALID    SILENTLY-INVALID    rejected    valid (surface_built)
g2-on-a-three-walled-point         n/a                 n/a                 n/a         valid (all_at_once)
law-into-a-three-walled-dent       n/a                 n/a                 n/a         valid (surface_built)
g2-boss-root                       n/a                 n/a                 n/a         valid (all_at_once)
law-at-a-corner                    n/a                 n/a                 n/a         valid (surface_built)
law-round-a-d                      n/a                 n/a                 n/a         refused after 1 try
blind-hole-near-edge               failed              failed              no result   valid (bridge_r1)
slot-near-edge                     failed              failed              no result   valid (surface_built)
boss-near-edge                     failed              failed              no result   valid (surface_built)
hole-near-corner                   SILENTLY-INVALID    failed              no result   valid (surface_built)
hole-through-edge                  failed              failed              no result   valid (rejoined)
hole-through-wall-foot             failed              failed              no result   valid (rejoined)
hole-by-a-wall-foot                failed              failed              no result   valid (bridge_r1)
hole-by-a-boss-root                SILENTLY-INVALID    SILENTLY-INVALID    rejected    valid (bridge_r1)
law-through-a-hole                 n/a                 n/a                 n/a         valid (rejoined)
step-0.2                           failed              failed              refused     suggested (R1, R4)
wall-foot-oversized                failed              failed              refused     suggested (R4, R5)
pocket-one-floor-edge-oversized    failed              failed              refused     suggested (R4, R5)
tapered-rib-top                    SILENTLY-INVALID    failed              refused     suggested (R4, R5)
rib-top-2mm                        SILENTLY-INVALID    failed              refused     suggested (R4, R5)
slot-floor-overlap                 failed              failed              refused     suggested (R4, R5)
plate-front-overlap                failed              failed              refused     suggested (R4, R5)
rounded-slab-top-oversized         valid               SILENTLY-INVALID    rejected    suggested (R5)
polygon-top-outline                valid               valid               accepted    valid (all_at_once)
polygon-top-outline-large          valid               valid               accepted    valid (all_at_once)
polygon48-top-outline              valid               valid               accepted    valid (all_at_once)
polygon-uprights                   valid               failed              refused     suggested (R4, R5)
faceted-arch-creases               valid               failed              refused     suggested (R4, R5)
faceted-arch-one-crease            valid               failed              no result   suggested (R4, R5)
faceted-arch-creases-oversized     failed              failed              refused     suggested (R4, R5)
roof-eave                          valid               valid               accepted    valid (all_at_once)
chamfer-lower-edge-oversized       failed              failed              refused     suggested (R4, R5)
wall-foot-on-stairs                failed              failed              refused     suggested (R4, R5)
sewn-half-cylinders                valid               SILENTLY-INVALID    rejected    refused after 1 try; offered R5
sewn-half-cylinders-tilted         SILENTLY-INVALID    SILENTLY-INVALID    rejected    refused after 1 try; offered R5
occt-1808-all-edges                failed              failed              no result   suggested (R4, R5)
occt-1822-oversized                CRASH               failed              refused     suggested (R4, R5)
occt-1701-equal-radius             SILENTLY-INVALID    valid               accepted    valid (all_at_once)
occt-1701-near-radius              valid               valid               accepted    valid (all_at_once)
```

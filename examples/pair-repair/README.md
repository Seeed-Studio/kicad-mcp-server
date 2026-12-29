# Four-layer pair routing regression

Open [the routed board](routed/design.kicad_pro). The W-shaped length correction on DATA_N is intentionally near an obstruction. This example tests geometry and rejection logic. It is unsuitable as a controlled-impedance reference.

Call `route_placed_pcb` on [the placement](placed/design.kicad_pcb) with a new output directory, ground_net `/GND`, copper_layers 4 and differential_pair `["/DATA_P","/DATA_N"]`. The default gap is 0.25 mm. Each leg needs two F.Cu-accessible pads. Keep the horizontal or vertical corridor clear. The router uses two 45-degree escapes and one optional outward length correction. It cannot negotiate arbitrary obstacles or change pair layers.

| Check | Result |
|---|---|
| Centered correction | 3 shorts and 3 mask bridges at J4 |
| Retried toward the input | Zero native ERC, DRC, parity or connectivity findings |
| Planar length difference | 2 mm before, below 0.001 mm after |
| Parallel overlap at target gap | 14.312 mm of about 39 mm per leg |
| Optional 5 mm uncoupled limit | Rejected, about 24.690 mm outside per leg |
| Additional full-route 0.249–0.251 mm gap rule | Two failures at fanout and correction |

Inspect [first attempt](routed/drc-attempt-1.json), [final default DRC](routed/drc.json), [independent tight-gap check](diagnostics/drc.json) and [rejected budget trial](diagnostics/design.routing.json). The independent limits are diagnostic inputs. Review the coupling tradeoff before accepting length tuning. Use `tune_pair=false` for a baseline.

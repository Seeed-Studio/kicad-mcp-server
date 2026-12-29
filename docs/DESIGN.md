# Prototype design

## Try a design

1. From a checkout, run `python -m pip install -e .` and `kicad-cli version`. Configure the [MCP client](CLIENTS.md#configuration) to run `kicad-mcp-server` from that Python environment.
2. Ask the client to call `create_xiao_media_carrier` with a **new** directory. Example MCP arguments on Windows are `{"output_dir":"C:/work/media-01"}`.
3. Open `carrier/design.kicad_pro` in KiCad 10. Inspect `carrier/drc.json` and `carrier/review.json`. The intermediate schematic and placement live in `sheet/` and `placed/`. Use a fresh directory for each run.

The [XIAO Media example](../examples/XIAO_Media/README.md) connects an ESP32S3 XIAO to external I²S microphone and amplifier modules, a write-only SPI display and I²C peripherals. The microphone and amplifier share clocks. Check the [schematic](../examples/XIAO_Media/carrier/schematic.pdf) and header order before wiring.

`clean` covers native ERC, DRC, schematic parity and unconnected items for this generator. Review advisories separately. The saved example uses 0.25 mm supply traces. Fresh builds use 0.50 mm for /5V and /3V3. Load current, voltage drop, return paths and hardware operation still require validation. The generator returns `production_ready: false`.

### Choose a workflow

| Goal | MCP tools | Example and scope |
|---|---|---|
| Check the toolchain | `create_led_indicator` | [LED indicator](../examples/indicator/README.md), fixed layout |
| Start with a pin map | `create_schematic_from_connections` | [Divider input](../examples/divider/input.json), one sheet, 12 parts or 18 with sections |
| Place and route | `create_pcb_from_schematic` then `route_placed_pcb` | [Divider stages](../examples/divider/README.md), small rectangular 2/4/6-layer boards with default rules |
| Inspect a saved board | `review_pcb_design` | Single-sheet 2/4/6-layer designs, native checks plus geometry and ground sampling |
| Reproduce an MCU study | `create_xiao_n6_prototype` | [XIAO N6 Rev B](../examples/XIAO_N6_RevB/README.md), fixed six-layer layout and precomputed routes specific to that design |

Use a new output directory for each stage. Pass the exact ground net name, such as `/GND`, to the router for copper pours. Set `net_widths_mm` on `route_placed_pcb` to override the 0.25 mm default, for example `{"/5V":0.5,"/3V3":0.5}`. The supported range is 0.25–0.65 mm. Explicit priority nets route first, followed by wider nets, then ground. Supply the same map as `power_widths_mm` to `review_pcb_design` to check the saved copper. Inspect partial output after any failed run. Never reuse the N6 routes after changing placement.

## Build from circuit blocks

Pass the [I2C link input](../examples/i2c-link/input.json) to `create_schematic_from_blocks` with a new `output_dir`. See the [routed example](../examples/i2c-link/README.md). The result includes the expanded parts, pin map and no-connect list for custom editing.

| Block kind | Parameters | Expansion |
| --- | --- | --- |
| `header` | ref, value, pins, optional socket | One vertical 2.54 mm header or socket with 2–8 pins. Use null for an unused pin. |
| `bypass` | ref, supply, ground, optional value and package | One capacitor, default 100n in 0603. Also supports 0805. |
| `i2c_pullups` | first, supply, sda, scl, optional value | Two 0603 resistors starting at R{first}, SDA then SCL. Default 4.7k. |
| `max98357a` | supply, ground, clock, ws, data, positive, negative, ref, bulk, ceramic | Left-channel TQFN-16 bridge amplifier with 10 µF and 100 nF bypass. Defaults to U1, C2 and C5. |
| `ics43434` | supply, ground, clock, ws, data, channel, mic, capacitor, pulldown | ICS-43434 with a 100 nF capacitor and a 100 kΩ SD pull-down. Defaults to left channel and MK1, C1, R3. |

See [XIAO Media Rev B](../examples/XIAO_Media/README.md) for the onboard microphone variant. Set `onboard_mic` to true on `create_xiao_media_carrier` to replace J3. In that variant, capacitor optimization moves only C2–C4 and preserves the microphone's C1. For an independently assembled block list, declare only actual externally driven nets in `power_inputs`, e.g. `["3V3","GND"]`. These add schematic-only PWR_FLAG symbols. Check pin functions against the [device datasheet](https://invensense.tdk.com/wp-content/uploads/2016/02/DS-000069-ICS-43434-v1.2.pdf).

Exact net names connect blocks. The generator rejects duplicate references, duplicate pull-up lines and nets with only one endpoint. Use at most 12 parts after expansion, or 18 with sections. Verify component ratings and bus loading separately.

## Group a schematic by function

`create_schematic_from_connections` exports a PDF beside the schematic, XML netlist and ERC report. Add a single-line `title` and optional ordered `sections` to the [divider input](../examples/divider/input.json).

```json
{
  "title": "Divider demo",
  "sections": [
    {"title": "Output filter", "refs": ["C1", "J1"], "note": "VOUT on pin 2"},
    {"title": "Divider", "refs": ["R1", "R2"]}
  ]
}
```

Each of the six available A4 sections holds one to three small parts. Include every reference exactly once. Omit sections to retain the original grid. In a capacitor/header pair, put Device:C first and a single-row Connector_Generic header second. A matching header pin can then share a horizontal wire with capacitor pin 1 when alignment permits. Other connections retain their net labels. Inspect the exported PDF for long labels and unusual symbol geometry. The generator checks pin connectivity against the KiCad netlist.

See the [sectioned XIAO schematic](../examples/XIAO_Media/sectioned/design.pdf).

## Place connectors and capacitors

Use `create_pcb_from_schematic` with a new output directory. This example anchors the divider header and moves its filter capacitor toward the output pin.

```json
{
  "schematic_path": "examples/divider/generated/design.kicad_sch",
  "output_dir": "tmp/divider-placement",
  "fixed_positions_mm": {"J1": [6.5, 7.46]},
  "capacitor_targets": {"C1": "J1.2"},
  "ground_net": "/GND"
}
```

Coordinates specify the footprint origin in millimeters from the board's top left, increasing right and down. The initial packing pass reserves fixed footprints before placing other parts. It requires a 1.5 mm board margin and 1 mm spacing between visible bounding boxes. Anchors constrain this generation pass only.

For each nominated capacitor, the target pin must share one net with it. Its other pad must be on the specified ground net, and the target component must also have a ground pad. The refinement pass translates each capacitor without rotation. It tests aligned positions and obstacle boundaries with 0.5 mm box clearance. A candidate must preserve or reduce both the target-pin distance and the distance to the nearest ground pad on the target component. A fixed capacitor cannot also be moved.

Inspect `capacitor_distances` in the result or `.placement.json`. Values measure straight-line pad-center separation, not routed length, loop inductance or electrical performance. Check routed paths and DRC before choosing a layout.

For the XIAO Media template, set `optimize_capacitors` to true on `create_xiao_media_carrier`. It refines C1–C4 while preserving the six connector origins, socket area and board legends. The default keeps the original placement.

## Compare routes

Call `optimize_pcb_routing` from the repository root with a fresh output directory.

```json
{
  "board_path": "examples/XIAO_Media/placed/design.kicad_pcb",
  "output_dir": "tmp/media-comparison",
  "ground_net": "/GND",
  "priority_nets": ["/BCLK", "/WS"],
  "net_widths_mm": {"/5V": 0.5, "/3V3": 0.5},
  "objective": "gap_fraction"
}
```

Each strategy starts from the unrouted placement. The cost of moving opposite an obstacle is 2 for `compact`, 4 for `balanced` and 8 for `coverage`, compared with 10 for an unobstructed straight step. To repeat one strategy, call `route_placed_pcb` with the same arguments except replace `objective` with `strategy` and change the output directory.

Read `comparison.json` for the ranking order and rejection reasons. The objective is minimized first, followed by the remaining tie breakers in order. Choose `vias` or `length_mm` to prioritize drill count or total trace length. The default `gap_fraction` divides missed opposite-layer ground samples by total samples. Inspect individual nets in each successful run's `review.json`. If no candidate qualifies, both `selected` and `board` are null. This workflow does not edit existing routes, enforce differential constraints or verify current capacity.

### Compare capacitor layouts after routing

Pass the [XIAO comparison arguments](../examples/XIAO_Media/compare-layouts.json) to `optimize_pcb_routing` from the repository root. Use a fresh output directory for each run. The example minimizes total routed trace length with a trial 25 mm cap on /5V.

| Inputs | Candidate set |
| --- | --- |
| No capacitor targets | Three routing strategies on the original layout |
| `capacitor_targets` | Original, translated and rotation-enabled layouts with balanced routing |
| `capacitor_targets` and `compare_all: true` | All nine combinations of the three layouts and three routing strategies |

Only nominate unlocked two-pad capacitors whose orientation may change. The rotation pass tries 0°, 90°, 180° and 270° relative to the input. It visits targets in reference order, choosing a legal position with the smallest combined power and ground pad distances for each capacitor. This greedy pass does not exhaust all combinations of capacitor orientations. Non-target parts keep their original poses.

Use `reserved_mm` for rectangular capacitor exclusions in board-relative [left, top, width, height] millimeters. These boxes do not restrict copper or create KiCad keepout zones. The example reserves the XIAO module area.

Inspect `comparison.json` for `selected`, `blockers`, the routed metrics and individual `rotation_deg` changes. The optional objective `pad_distance_mm` sums both pad-center distances over all targets. Prefer a routed metric when interconnect length or via count drives the design. To repeat one candidate with `route_placed_pcb`, pass its `placement_mode` and `strategy` along with the same targets, exclusions, ground and routing rules. Omit optimizer-only parameters `compare_all`, `objective` and `max_net_lengths_mm`.

### Bend and length controls

The router favors 45° changes in direction. A 90° turn or sharper reversal costs 140 extra search units versus 18 for a gentler turn. These are soft preferences so a constrained escape can still connect.

To compare routes by geometry, set `objective` to `outside_bends` in `optimize_pcb_routing`. This counts tight two-segment joints outside same-net pads. Inspect `tight_bends` for the full count including pads. The check does not classify multiway junctions.

Use `max_net_lengths_mm` to reject excessive detours before ranking. For example, `{"/5V": 25}` sets an experimental 25 mm cap for the example above. Check `net_lengths_mm` for each candidate. Missing nets and lengths above the cap block selection. This filter sums track segments across all branches, excludes via barrels and uses the reviewer's four-decimal millimeter precision. It does not measure pin-to-pin timing or voltage drop. Omit the filter for single-strategy routing.

### Local retries and ground stitching

If a connection fails, the router can temporarily remove one previously planned net near the failed endpoints. It tries the blocked net first and then restores the displaced connection with its original width. Both must succeed before the change is kept. The budget is four attempts per candidate. Explicit priority nets are protected from removal. A supply with only a width override can still move. Check its new length in `review.json`. These retries only affect routes generated in the current run.

Set `stitch_limit` on either routing tool to allow up to 32 extra ground vias per board. The default is zero. For each non-ground via, priority nets first, the router looks for a clear site 1.2–2.0 mm away in ground fill on both layers. It skips locations already within 2 mm of a ground via or plated ground pad. The limit is a maximum, and added vias count toward the via objective.

Inspect `repairs` and `stitches` in the routing report or comparison candidates. Compare runs with the same layout and constraints before enabling stitching. A clean DRC and ground coverage samples alone cannot verify return impedance or EMI.

## Codex skills

The repository includes [kicad-board-design](../.agents/skills/kicad-board-design/SKILL.md), [kicad-pcb-routing](../.agents/skills/kicad-pcb-routing/SKILL.md) and [kicad-pcb-review](../.agents/skills/kicad-pcb-review/SKILL.md). Git checkout and pull update them with the server. Start a new Codex session in this checkout after syncing. The Python package installs the MCP server separately from these instructions.

- `$kicad-board-design` Generate a XIAO Media carrier in a new folder and report the native checks.
- `$kicad-pcb-routing` Compare three routes from my saved placement and explain the via and length tradeoffs.
- `$kicad-pcb-review` Inspect my saved carrier, using /GND as the reference net. List return-path concerns by coordinate.

For optional use across projects on Windows, run this once from the repository root. The links follow this checkout, including branch changes. Existing destinations are skipped.

```powershell
$skills = Join-Path $HOME '.codex/skills'
New-Item -ItemType Directory -Force -Path $skills | Out-Null
foreach ($name in 'kicad-board-design', 'kicad-pcb-routing', 'kicad-pcb-review') {
    $destination = Join-Path $skills $name
    $source = (Resolve-Path ".agents/skills/$name" -ErrorAction Stop).Path
    if (-not (Test-Path -LiteralPath $destination)) {
        New-Item -ItemType Junction -Path $destination -Target $source
    }
}
```

When changing tool names, update the skills as needed and run `python -m pytest tests/test_tools/test_skill_contract.py -q`.

## Revision and fixture checks

Use `compare_schematic_revisions` with `before_path` and `after_path` pointing
to saved .kicad_sch files. It exports both via KiCad CLI into a temporary
directory. Check `same_pin_nets` separately from `part_changes`. A renamed net
is reported even when the physical connections remain identical.

Use `check_xiao_swd` with `board_path` pointing to a USB-up .kicad_pcb.
This checks [XIAO STM32C5 carrier pads 23–26](https://github.com/Seeed-Studio/OSHW-XIAO-Series/tree/7a0866f5ac465c1e5637a8c18621ea067ef58051/Seeed%20Studio%20XIAO%20Series%20Library)
against the saved board through pcbnew. The default center tolerance is 0.05 mm.
Use `net_names` to map signal names, for example `{"NRST":"/RESET_N"}`.
This is a geometric screen for the C5 pattern. Check probe access and the
specific product pinout separately. The N6 generator writes swd.json.

## Design roadmap

1. Review remaining ground gaps and tight bends on the [Media carrier](../examples/XIAO_Media/README.md#利用同网金属化通孔换层).
2. Validate the [Rev B audio and control panel](../examples/XIAO_Media/README.md) with actual display, speaker and power limits. See the [socket audit](../examples/XIAO_Media/rev-b-audio/resources.json).
3. Review the N6 power sequence, boot configuration, HDI fabrication limits and assembly clearance before prototype testing.


## Onboard audio

Enable both `onboard_amp` and `onboard_mic` on the XIAO Media generator for the [audio prototype](../examples/XIAO_Media/rev-b-audio/design.pdf). J4 becomes a two-pin speaker connection. Neither output is ground. Preserve the project-local symbol table and MediaAudio library. The TQFN escape pattern is specific to the unrotated MAX98357A with SD_MODE tied to VDD and its exposed pad grounded. Its fixed-width escapes must be checked against project-specific width targets. The board still requires power, thermal and audio validation.

## Fabrication review

Use `export_fabrication_bundle(board_path, output_dir)` with a new directory and a flat KiCad 10 project. Save all edits first. The tool copies matching board, schematic, project, optional rules and simple project-local libraries, refills zones on the copy and requires clean ERC, DRC, connectivity and schematic parity. Review ignored checks in the reports.

The fabrication folder contains all copper layers, masks, paste, silk, outline and Excellon drills. Compare the SHA-256 manifest, BOM and both-side millimetre positions against the assembly drawing. Check rotations, through-hole parts, origin, stackup and material specifications separately. Tested on the two-layer Media audio and six-layer N6 Rev B examples. No ordering or production approval.

## Route constraints

Call `check_routing_constraints` with exact nets, an unused output directory, max skew in mm and a source note. Supply both gap limits for a differential pair. Optional width, length and uncoupled limits generate native [KiCad rules](https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html). Single-sheet KiCad 10 projects only. Existing custom rules are never replaced. Inspect the generated .kicad_dru, drc.json and constraints.json. The native pair recognizer depends on naming. The separate geometry check unions same-layer, parallel projections inside the edge-gap interval. It excludes via barrels and pads and rejects curved pair tracks.

Diagnostic exercise on the six-layer N6 Rev B example using /USB_DP and /USB_DM with a deliberately tight 0.02 mm skew, 0.12–0.20 mm gap and 0.5 mm uncoupled budget. KiCad reported 1.942 mm total skew. Neither net had parallel overlap in this interval. These are regression inputs, not USB requirements. Both nets branch. Review specific connector-to-MCU paths and obtain the actual stackup before changing geometry or assessing impedance.

## Mechanical constraints and candidate rejection

In `create_pcb_from_schematic`, use `preferred_edges={"J1":"right"}` for a soft edge preference and `reserved_mm=[[0,0,12,8]]` for component exclusions measured from the upper left. Fixed origins and capacitor refinement respect the rectangles. These do not create copper keepouts. Supply the same exclusions when rerunning capacitor optimization.

In `optimize_pcb_routing`, set `max_outside_bends=0` to reject acute bends outside pads. Combine `matched_nets` with `max_skew_mm` to compare total planar track lengths. This filters generated candidates. It does not tune serpentine geometry or include via delays. Failed candidates stay available for review. A null selection requires further layout work.

## ESP32S3 Media resources

Run `check_xiao_media_resources` on the nets field of ports.json. D2 is reserved. D9 carries amplifier data, so assigning MISO to it fails. Compare the socket with the [Seeed pinout](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/). Pass a mapping of peak loads in mA by rail and component as loads_ma and available current after derating as available_ma. Include regulator input in the 5V budget if derived from the same source. Check simultaneous peaks, including radio and amplifier startup. A null margin means unknown. The USB input voltage and typical board consumption do not specify a guaranteed accessory current.

Rebuild the panel with `create_media_panel`. Its J1 mates via a cable with carrier J6. Run the [MicroPython checkout](../examples/XIAO_Media/README.md) only after checking the physical assembly.

## Multilayer routing

Use `copper_layers=4` or `6` with `route_placed_pcb` or `optimize_pcb_routing` on an unrouted rectangular placement. Omit the option to retain the layer count. Only a two-layer copy can be promoted. Use default rules, front-side components and through vias. With a ground net the router reserves In1 for ground on four layers and In1 plus In4 on six. The two-layer opposite-side penalty is disabled for deeper stacks. Review samples any adjacent filled ground and does not model current paths.

The 1.6 mm demonstration stack is illustrative. Confirm copper and dielectric thicknesses with the fabricator. Physical copper declarations must match enabled layers for export. On the Media panel, four and six layers each produced 107 tracks and 22 vias. Both passed native checks and full Gerber export. Four layers used 20 inner tracks, six used 21. For an openable six-layer example see [the panel copy](../examples/XIAO_Media/panel-6layer/design.kicad_pro).

See the [pair tuning and DRC retry regression](../examples/pair-repair/README.md) for the supported differential corridor, uncoupled length veto and limits.

## Selected BGA escapes

Set `bga_pins={"U1":["C3"]}` in route_placed_pcb or optimize_pcb_routing to add a diagonal track and 0.50/0.30 mm through via. The worker tries four half-pitch offsets on a regular front-side array of circular lands and starts the remaining route on B.Cu. Use only with verified drill and annular ring limits. The native test routes the center of a 1.27 mm BGA-25. The general 80 pad limit still applies. Dense N6 HDI escapes, blind vias and via-in-pad are outside this mode.

## STM32 pin constraints

Use `check_stm32_pin_constraints` with a saved schematic, reference and a local MCU XML file from ST open pin data. Check the exact RefName and Package first. The [N6 audit](../examples/XIAO_N6_RevB/pin-audit.json) records both input mappings. Pass requested_functions as functions and expected_pin_nets as connections. The tool compares symbol names, exported balls, NC and power connectivity, and requested muxes. Check package aliases manually. XML does not establish rail voltages, startup sequencing or analog limits.

## Automatic schematic organization

Use `auto_sections=true` on `create_schematic_from_connections` or `create_schematic_from_blocks` to produce up to six A4 panels for up to eighteen parts. The returned sections include headings, references and short net summaries. The heuristic prioritizes ICs and microphones, groups left and right connector halves and discounts common supply nets. It cannot infer which bypass capacitor is physically closest from shared net labels. Use explicit sections to override assignments. Re-export and compare pin connectivity with `compare_schematic_revisions` after layout changes.

The [automatically grouped Media schematic](../examples/XIAO_Media/auto-sections/design.pdf) uses the audio prototype netlist and keeps the original engineering project separate.

## Local data sheet tables

For optional PDF support install the extra with `python -m pip install -e ".[datasheets]"`. Pass a local searchable PDF to `extract_datasheet_constraints`. For [DS14791 Rev 12](https://www.st.com/resource/en/datasheet/stm32n657z0.pdf#page=141), use pages [141] and symbols ["VDDA18USB", "VDDSMPS", "VDDCORE"]. The first two give numerical candidates. The multi-condition VDDCORE row remains unresolved. Verify the exact PDF revision, units, operating mode, footnotes and any continuation rows visually. The extractor matches explicit leading symbols and a Min/Typ/Max/Unit header. It does not infer limits from scanned pages or program routing rules. Keep the SHA-256, page and table reference with any manually confirmed constraints.

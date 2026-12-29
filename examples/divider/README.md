# Generate a schematic from a connection list

Use the FastMCP tool `create_schematic_from_connections` with [input.json](input.json)
and add an `output_dir` pointing to a **new** directory. This example connects
two 10 kΩ resistors in series from VIN to GND and puts 100 nF across the lower
resistor. J1 pins 1, 2 and 3 are VIN, VOUT and GND. With negligible output load,
the steady-state output is half the input.

![KiCad schematic detail](preview.png)

From the repository root with the package installed and KiCad 10 standard
libraries available, run this Python example once per new output path.

```python
import asyncio
import json
from pathlib import Path

from fastmcp import Client
from kicad_mcp_server.server import mcp

async def main():
    params = json.loads(Path("examples/divider/input.json").read_text(encoding="utf-8"))
    params["output_dir"] = "divider-output"
    async with Client(mcp) as client:
        result = await client.call_tool("create_schematic_from_connections", params)
        print(result.data)

asyncio.run(main())
```

Use one entry per part with a unique reference. Each named net takes at least
two distinct `REF.PIN` endpoints. List unused pins in an optional top-level
`no_connect` array. Every pin must appear exactly once. The tool checks numbered
footprint pads against symbol pins, exports the XML netlist, compares component
values, footprints and connected nets, and reports the ERC finding count.
Review erc.json even when generation succeeds. Failed builds may leave files.

The first version supports up to 12 small, non-inherited, single-unit parts
on one A4 sheet. Short wire stubs with matching local labels connect the nets.
Check annotation clearance on unfamiliar symbols. The tool does not validate
the physical package, select component ratings, or create a PCB.

## Create a placed board

Call the MCP tool `create_pcb_from_schematic` from the repository root with the following arguments.
Use absolute paths if the MCP server starts elsewhere.

```json
{
  "schematic_path": "examples/divider/generated/design.kicad_sch",
  "output_dir": "divider-placed",
  "width_mm": 30,
  "height_mm": 20
}
```

Open [the example project](placed/design.kicad_pro) to inspect the result.

![Placed divider](placed/top.png)

This is a new two-layer project with default rules, not an update to an existing
board. Save the source sheet first. Only the schematic is copied. Custom project
rules, libraries, routing, locked positions and mechanical constraints are not
transferred. Requires KiCad 10 with pcbnew and installed standard footprints.
Use a single sheet with 1–12 annotated single-unit parts, each with a standard
footprint and a netlist entry for every numbered pad. The destination directory
must not exist.

The worker puts J connectors near the left edge and prioritizes parts sharing
nets with placed components. It minimizes a weighted Manhattan distance between
bounding-box centers using a greedy search, without rotating footprints. It
reserves 1.5 mm to the outline and 1 mm between bounding boxes including visible
text. Try a larger board if the search fails. Check physical connector access
and component orientation yourself before routing.

The placement JSON gives footprint origins in mm from the top-left corner,
with positive Y downwards. After saving, the worker reloads the board and
checks every numbered pad against the exported netlist. The tool returns
separate counts for schematic differences (`parity`), other DRC findings
(`violations`) and remaining airwires (`unconnected`). This example has
three nets, nine pads and six airwires. No tracks are generated.

## Route a copy of the placed board

Call `route_placed_pcb` with the following arguments from the repository root.
The board, project and schematic must have the same base name.

```json
{
  "board_path": "examples/divider/placed/design.kicad_pcb",
  "output_dir": "divider-routed",
  "ground_net": "/GND"
}
```

Open [the routed project](routed/design.kicad_pro) and [the DRC report](routed/drc.json).
The example has 16 track segments, no vias and two filled ground zones.
The six initial airwires are connected. The preview was exported separately.

![Routed divider](routed/top.png)

Use a new output directory. The source remains unchanged. Omit ground_net to
skip pouring copper, or use the exact board net name including the leading slash
for local labels. The router connects each net to its growing tree on a 0.2 mm
grid. It penalizes bends and layer changes. Straight and diagonal tracks are
0.25 mm wide with a target clearance of 0.25 mm. Through vias use 0.65 mm
diameter and 0.30 mm drill. Ground pours use solid connections on both sides.

This experimental tool targets small rectangular two-layer boards from the
placement step, up to 82 mm per side and 80 pads. Use front-mounted parts,
standard pads and default rules. Existing routing, zones and custom rule files
are unsupported. The search does not rip up earlier nets or handle differential
pairs, impedance, length matching or thermal requirements. A routing failure
can leave a partial project. Inspect the report and geometry before fabrication.
The clean flag requires zero unconnected items, schematic differences and
reported DRC violations under the project's enabled rules.

## Compare the two saved boards

Use the repository skill `$kicad-pcb-review` and the MCP tool `review_pcb_design`.
Supply `board_path` and `ground_net` (here `/GND`). Optional `power_widths_mm`
maps exact net names to project-specific minimum track widths. Without this
input no power width threshold is applied. The default same-side bounding
box gap for screening is 0.5 mm. The tool reviews a temporary copy of the
saved files, including any adjacent project rule file, without refilling zones.

Compare [placement review](placed/review.json) with [routing review](routed/review.json).
The example goes from six airwires to zero and has two filled ground layers.
The saved routed board has eight missing reference samples near the two
non-ground J1 pads. These are consistent with through-hole clearance openings.
Two right-angle corners outside pads warrant visual review. The third is
inside a pad. These advisories are separate from native KiCad findings.
The example has no specified power width targets. Sampling cannot establish
return continuity, signal integrity or current capacity.

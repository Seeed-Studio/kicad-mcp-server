# KiCad MCP Server

A Model Context Protocol (MCP) server for KiCad that lets AI assistants analyze schematics, inspect PCBs, trace connections, validate designs, generate embedded code, and build prototype boards from pin connections or fixed templates.

[Quick start](#try-a-design) · [Codex skills](#codex-skills) · [Configuration](#configuration) · [Tool reference](#available-tools-reference)

[![XIAO Media carrier, top view](examples/XIAO_Media/carrier/top.png)](examples/XIAO_Media/README.md)

## Features

- **Schematic Analysis** - Components, nets, symbols, hierarchical sheets
- **PCB Analysis** - Footprints, tracks, routing quality, signal/power integrity via pcbnew API
- **Netlist Tracing** - Netlist-based pin-level connection tracking
- **Design Validation** - ERC/DRC via kicad-cli (headless, CI friendly)
- **Pin Analysis** - Pin function detection, conflict analysis, pinmux config
- **Code Generation** - Device tree (.dts) and hardware test code generation
- **Project Management** - Create KiCad projects from templates
- **Parts Registry** - Search 21,000+ verified parts on an open, no-login registry ([PartReel](https://partreel.com) by default, `PARTS_REGISTRY_URL` to change) and download footprints/symbols/3D into the project; downloads are host-allowlisted, extension-checked and size-capped

## Requirements

- Python 3.10+ for the server
- KiCad 8+ for basic analysis. Use KiCad 10 with its standard symbol and footprint libraries for the design workflows below.
- For generation, ensure KiCad Python can import `pcbnew`. Set `KICAD_PYTHON` to its executable if auto-discovery fails.
- `kicad-cli` in PATH (included with KiCad)

## Installation

### Recommended: Install into KiCad Python (Full PCB Analysis)

KiCad ships with its own Python that includes the `pcbnew` module. Installing into this Python gives you full PCB analysis capabilities (precise track lengths, via statistics, signal integrity, power integrity).

**Step 1**: Find your KiCad Python path:

| Platform | Path |
|----------|------|
| Windows | `C:\Program Files\KiCad\<version>\bin\python.exe` |
| macOS | `/Applications/KiCad/KiCad.app/Contents/Frameworks/python3` |
| Linux | `/usr/bin/python3` (if kicad python bindings installed) |

**Step 2**: Install the package into KiCad Python:

```bash
# Windows example (KiCad 10.0)
"C:\Program Files\KiCad\10.0\bin\python.exe" -m pip install fastmcp
"C:\Program Files\KiCad\10.0\bin\python.exe" -m pip install -e .

# macOS example
/Applications/KiCad/KiCad.app/Contents/Frameworks/python3 -m pip install fastmcp
/Applications/KiCad/KiCad.app/Contents/Frameworks/python3 -m pip install -e .
```

**Step 3**: Configure MCP to use KiCad Python (see Configuration section below).

### Fallback: Install into System Python (Limited PCB Analysis)

If you skip KiCad Python setup, the server still works but falls back to text-based PCB parsing. You get basic data (track counts, net names, widths) but lose precise lengths, design rules, and signal integrity analysis.

```bash
pip install -e .
```

## Try a design

1. From a checkout, run `python -m pip install -e .` and `kicad-cli version`. Configure the [MCP client](#configuration) to run `kicad-mcp-server` from that Python environment.
2. Ask the client to call `create_xiao_media_carrier` with a **new** directory. Example MCP arguments on Windows are `{"output_dir":"C:/work/media-01"}`.
3. Open `carrier/design.kicad_pro` in KiCad 10. Inspect `carrier/drc.json` and `carrier/review.json`. The intermediate schematic and placement live in `sheet/` and `placed/`. Use a fresh directory for each run.

The [XIAO Media example](examples/XIAO_Media/README.md) connects an ESP32S3 XIAO to external I²S microphone and amplifier modules, a write-only SPI display and I²C peripherals. The microphone and amplifier share clocks. Check the [schematic](examples/XIAO_Media/carrier/schematic.pdf) and header order before wiring.

`clean` covers native ERC, DRC, schematic parity and unconnected items for this generator. Review advisories separately. The saved example uses 0.25 mm supply traces. Fresh builds use 0.50 mm for /5V and /3V3. Load current, voltage drop, return paths and hardware operation still require validation. The generator returns `production_ready: false`.

### Choose a workflow

| Goal | MCP tools | Example and scope |
|---|---|---|
| Check the toolchain | `create_led_indicator` | [LED indicator](examples/indicator/README.md), fixed layout |
| Start with a pin map | `create_schematic_from_connections` | [Divider input](examples/divider/input.json), one sheet, up to 12 single-unit parts |
| Place and route | `create_pcb_from_schematic` then `route_placed_pcb` | [Divider stages](examples/divider/README.md), small rectangular two-layer boards with default rules |
| Inspect a saved board | `review_pcb_design` | Single-sheet two-layer designs, native checks plus geometry and ground sampling |
| Reproduce an MCU study | `create_xiao_n6_prototype` | [XIAO N6 Rev B](examples/XIAO_N6_RevB/README.md), fixed six-layer layout and precomputed routes specific to that design |

Use a new output directory for each stage. Pass the exact ground net name, such as `/GND`, to the router for copper pours. Set `net_widths_mm` on `route_placed_pcb` to override the 0.25 mm default, for example `{"/5V":0.5,"/3V3":0.5}`. The supported range is 0.25–0.65 mm. Wider nets route first, with ground last. Supply the same map as `power_widths_mm` to `review_pcb_design` to check the saved copper. Inspect partial output after any failed run. Never reuse the N6 routes after changing placement.

## Codex skills

The repository includes [kicad-board-design](.agents/skills/kicad-board-design/SKILL.md) and [kicad-pcb-review](.agents/skills/kicad-pcb-review/SKILL.md). Git checkout and pull update both with the server. Start a new Codex session in this checkout after syncing. The Python package installs the MCP server separately from these instructions.

- `$kicad-board-design` Generate a XIAO Media carrier in a new folder and report the native checks.
- `$kicad-pcb-review` Inspect my saved carrier, using /GND as the reference net. List return-path concerns by coordinate.

For optional use across projects on Windows, run this once from the repository root. The links follow this checkout, including branch changes. Existing destinations are skipped.

```powershell
$skills = Join-Path $HOME '.codex/skills'
New-Item -ItemType Directory -Force -Path $skills | Out-Null
foreach ($name in 'kicad-board-design', 'kicad-pcb-review') {
    $destination = Join-Path $skills $name
    $source = (Resolve-Path ".agents/skills/$name" -ErrorAction Stop).Path
    if (-not (Test-Path -LiteralPath $destination)) {
        New-Item -ItemType Junction -Path $destination -Target $source
    }
}
```

When changing tool names, update both skills as needed and run `python -m pytest tests/test_tools/test_skill_contract.py -q`.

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

1. Reduce ground-plane gaps and via count on the Media carrier while maintaining the requested supply widths.
2. Extract XIAO socket and connector profiles with pin-conflict tests. Use them to design a carrier with onboard audio, display power and controls.
3. Review the N6 power sequence, boot configuration, HDI fabrication limits and assembly clearance before prototype testing.

## Configuration

### Claude Desktop

Edit your config file:
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`
- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Linux**: `~/.config/Claude/claude_desktop_config.json`

**With KiCad Python (recommended):**

```json
{
  "mcpServers": {
    "kicad": {
      "type": "stdio",
      "command": "C:\\Program Files\\KiCad\\10.0\\bin\\python.exe",
      "args": ["-m", "kicad_mcp_server"],
      "cwd": "C:\\Users\\YourName\\Desktop\\kicad-mcp-server"
    }
  }
}
```

**With system Python (fallback):**

```json
{
  "mcpServers": {
    "kicad": {
      "type": "stdio",
      "command": "python",
      "args": ["-m", "kicad_mcp_server"],
      "cwd": "C:\\Users\\YourName\\Desktop\\kicad-mcp-server"
    }
  }
}
```

### Claude Code CLI

```bash
# With KiCad Python (recommended)
claude mcp add kicad -s user -- "C:\Program Files\KiCad\10.0\bin\python.exe" -m kicad_mcp_server

# With system Python (fallback)
claude mcp add kicad -s user -- python -m kicad_mcp_server
```

### Cursor / Windsurf / Other MCP Clients

Use the same config structure with your client's MCP settings. Point `command` to KiCad Python for full analysis, or `python` for fallback mode.

### Verify Installation

After restarting your AI client, ask it:

> "What tools are available for KiCad?"

You should see a list of KiCad MCP tools. To verify pcbnew is working:

> "Get PCB statistics for MyBoard.kicad_pcb"

If the response shows **Design Rules** section with clearance/width values, pcbnew is active. If it shows **board dimensions as approximation**, you're in text-only mode.

Common issues:
1. KiCad is installed and `kicad-cli` is accessible
2. The `cwd` path in your config points to the correct directory
3. Python can import the package (`python -c "import kicad_mcp_server"`)

## Usage

Once configured, you can interact with your KiCad projects through natural language in your AI assistant. Below are common workflows.

### 1. Analyze a Schematic

Point the AI to your `.kicad_sch` file and ask questions:

> "List all components in C:\Projects\MyBoard\MyBoard.kicad_sch"

> "Show me all the power nets in MyBoard.kicad_sch"

> "Find all resistors with value 10k"

The AI will call tools like `list_schematic_components`, `list_schematic_nets`, `search_symbols` behind the scenes.

### 2. Trace Connections (Netlist-based)

First export a netlist, then trace connections with pin-level accuracy:

> "Generate a netlist from MyBoard.kicad_sch"

> "Trace all connections from U1"

> "What pins are connected to the I2C_SDA net?"

This uses `generate_netlist` and `trace_netlist_connection` to follow the exported pin connections.

### 3. Validate Your Design

Run electrical and design rule checks:

> "Run ERC on MyBoard.kicad_sch and show me any errors"

> "Run DRC on MyBoard.kicad_pcb"

> "Are there any unconnected pins?"

Uses `run_erc`, `run_drc`, and `detect_pin_conflicts`.

### 4. Analyze PCB

> "Get statistics for MyBoard.kicad_pcb"

> "List all footprints on the top layer"

> "Find all tracks on the VDD_nRF net"

> "Analyze PCB routing quality"

> "Check signal integrity - are USB differential pairs length-matched?"

> "Analyze power integrity - how's the GND coverage?"

### 5. Create a New Project

> "Create a new KiCad project called LED_Blinker in C:\Projects"

> "Add a 1k resistor called R1 to the schematic"

> "Add an LED called D1"

> "Add a wire from R1 pin 2 to D1 pin 1"

### 6. Pin Analysis and Code Generation

> "Analyze pin functions for U1 in MyBoard.kicad_sch"

> "Detect any pin conflicts in the design"

> "Generate a device tree file for the STM32 on this board"

> "Generate pytest hardware tests for all I2C devices"

## Available Tools Reference

### Schematic Analysis

| Tool | Description |
|------|-------------|
| `list_schematic_components` | List components with filtering by type, value, or DNP status |
| `list_schematic_nets` | List all nets, optionally filter power nets |
| `get_schematic_info` | Project metadata and statistics |
| `search_symbols` | Search components by pattern (regex) |
| `get_symbol_details` | Detailed info for a specific component |

### PCB Analysis

| Tool | Description |
|------|-------------|
| `list_pcb_footprints` | List footprints with optional layer filter |
| `get_pcb_statistics` | Board dimensions, layer count, design rules |
| `find_tracks_by_net` | Track segments, lengths, widths, vias for a specific net |
| `analyze_pcb_nets` | Routing analysis: width/via distribution, net length ranking |
| `analyze_pcb_signal_integrity` | Diff pair matching, RF traces, longest signal nets |
| `analyze_pcb_power_integrity` | Power zones, GND coverage, power routing analysis |

### Netlist Analysis

| Tool | Description |
|------|-------------|
| `generate_netlist` | Export netlist from schematic via kicad-cli |
| `trace_netlist_connection` | Trace all connections from a component/pin |
| `get_netlist_nets` | List all nets with pin connections |
| `get_netlist_components` | List components with their net connections |

### Validation

| Tool | Description |
|------|-------------|
| `run_erc` | Electrical Rules Check on schematic |
| `run_drc` | Design Rules Check on PCB |
| `detect_pin_conflicts` | Find conflicting pin connections |

### Editing

| Tool | Description |
|------|-------------|
| `create_kicad_project` | Create an empty project (default) or one from a KiCad template (`template="Arduino_Uno"`) |
| `add_component_from_library` | Add component with symbol from library |
| `add_wire` | Add wire connection |
| `add_label` | Add local label |
| `setup_pcb_layout` | Initialize PCB with dimensions (does not replace an existing board without `overwrite=True`) |
| `export_gerber` | Export Gerber files |

## Editing Limitations

Schematic editing is **experimental**. KiCad has no Python API for schematic editing, so tools use manual S-expression manipulation. When adding components via `add_component_from_library`, the tool automatically reads the symbol definition from KiCad's library files and inserts it into the schematic — this ensures proper rendering.

Known limitations:
- Wire connections may not form perfect electrical connections
- Visual alignment is basic
- The editing tools write the file directly. KiCad does not read a change to a file that it has open, and the next save in KiCad removes the change. Thus each editing tool refuses the write when KiCad has the file open (KiCad writes the lock file `~<file name>.lck` next to it). Close the schematic editor or the PCB editor before the edit, and open the file again after the edit.
- After a crash of KiCad, the lock file stays and the tools refuse the write. Open the file in KiCad and close it again, or delete the lock file.
- The schematic editor locks only the root schematic. To find the root schematic of a sub-sheet, the tools read the sheet hierarchy of the projects in the directory of the sub-sheet and in its parent directories. They cannot find the root schematic of a sub-sheet outside the directory tree of its project (for example `../common/power.kicad_sch`). Thus the tools do not see when KiCad has such a sub-sheet open.

Review generated schematics and layouts in KiCad before fabrication.

## Troubleshooting

### "KiCad template not found" / "KiCad's Python (pcbnew) not found"

Make sure KiCad is installed at the standard path:
- **Windows**: `C:\Program Files\KiCad\<version>\`
- **macOS**: `/Applications/KiCad/`
- **Linux**: `/usr/share/kicad/`

`create_kicad_project` writes empty projects with KiCad's own `pcbnew` module, using KiCad's bundled Python when the server runs under another interpreter. For a non-standard install, set `KICAD_PYTHON` to KiCad's python executable.

### "kicad-cli not found"

Add KiCad's bin directory to your PATH:
```bash
# Windows example
set PATH=%PATH%;C:\Program Files\KiCad\10.0\bin

# Linux/macOS example
export PATH="/usr/bin:$PATH"
```

### "pcbnew module not found" / PCB analysis is limited

pcbnew is only available in KiCad's bundled Python. Two options:

**Option A (recommended)**: Configure MCP to use KiCad Python — see [Installation](#recommended-install-into-kicad-python-full-pcb-analysis).

**Option B**: Accept text-only mode. You'll still get basic PCB data (footprints, track counts, net names) but without precise lengths or design rules.

### Python 3.14 install fails

Make sure you have `pip >= 26.0`:
```bash
pip install --upgrade pip
pip install -e .
```

## Resources

- [KiCad Documentation](https://docs.kicad.org/)
- [KiCad File Format Spec](https://dev-docs.kicad.org/en/file-formats/)
- [Model Context Protocol](https://modelcontextprotocol.io/)
- [kicad-cli Documentation](https://docs.kicad.org/en/cli/)

## Acknowledgments

Thanks to all contributors and community feedback:
- [@raffaeler](https://github.com/raffaeler) for KiCad 10 compatibility testing and feedback (#9)
- [@shivam5594](https://github.com/shivam5594) for Python 3.14 install issue report (#11)
- [@derekc00](https://github.com/derekc00) for lint fixes (#10)
- [@befedo](https://github.com/befedo) for SchematicComponent dataclass access bug report and patch (#13)

## License

MIT

The N6 data includes [ST license terms](src/kicad_mcp_server/tools/n6/ST-LICENSE.txt).

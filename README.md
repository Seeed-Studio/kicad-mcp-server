# KiCad MCP Server

Give your AI assistant access to saved KiCad projects through the [Model Context Protocol](https://modelcontextprotocol.io/). Ask which pins share a net, what changed between two schematic revisions, or why a board fails DRC. The server reads local project files and runs KiCad tools on your machine.

[Setup guide](docs/CLIENTS.md) · [Tool examples](docs/USAGE.md) · [Design workflows](docs/DESIGN.md) · [Documentation](docs/README.md)

## What you can do

| Task | Example request |
| --- | --- |
| Trace connections | “Follow SDA across sheets and list each connected reference and pin.” |
| Review changes | “Compare these two schematics. Separate part changes from rewired pins.” |
| Check a board | “Run ERC and DRC. Group violations by net and list unconnected pads separately.” |
| Inspect routing | “Measure the narrowest trace on /VIN and flag sections below 0.5 mm.” |
| Prepare firmware | “Identify the I²C devices, SPI buses and GPIO assignments in this schematic.” |
| Export files | “Export the schematic as SVG and the board as a STEP model.” |

Experimental design tools can also turn a pin map into a single-sheet schematic, place parts and route small rectangular boards with two, four or six copper layers. See [design limits and examples](docs/DESIGN.md#choose-a-workflow) before starting a new board.

## Quick start

### 1. Install from source

Use Python 3.10+ and put KiCad's `kicad-cli` on your PATH. For board generation, use KiCad 10 with its standard symbol and footprint libraries.

```sh
git clone --branch feature/xiao-media-routing https://github.com/Seeed-Studio/kicad-mcp-server.git
cd kicad-mcp-server
python -m pip install -e .
kicad-cli version
python -c "import sys, kicad_mcp_server; print(sys.executable)"
```

For full PCB analysis, use a Python environment that can import `pcbnew`. If the generation tools cannot find KiCad Python, set `KICAD_PYTHON` to its executable.

### 2. Connect your assistant

For clients that use `mcpServers`, add this entry to the client configuration. Replace `python` with the absolute interpreter path printed above if the client uses a different environment. On Windows, use forward slashes or double backslashes in JSON paths.

```json
{
  "mcpServers": {
    "kicad": {
      "command": "python",
      "args": ["-m", "kicad_mcp_server"]
    }
  }
}
```

Restart the client. See [client-specific setup](docs/CLIENTS.md#configuration) for Claude Desktop, Claude Code and other stdio clients.

### 3. Verify with a saved schematic

Replace the example path with an absolute path on your machine.

> Use the KiCad MCP server to open `/work/controller/controller.kicad_sch` for inspection. List the sheets, count the components and show the pins on U1. Leave the files unchanged.

Check that the assistant calls `get_schematic_info` or `list_schematic_components`. If the tools are missing, check the [installation and interpreter settings](docs/CLIENTS.md#troubleshooting).

## Working with project files

- Save changes in KiCad before asking for analysis. The server reads files on disk.
- Close the relevant editor before requesting edits. Use a new output directory for generated boards.
- Review native ERC and DRC results alongside layout advisories. Passing these checks does not establish current capacity, signal integrity or manufacturing readiness.

## Codex skills

This repository includes [board design](.agents/skills/kicad-board-design/SKILL.md), [routing](.agents/skills/kicad-pcb-routing/SKILL.md) and [PCB review](.agents/skills/kicad-pcb-review/SKILL.md) instructions for Codex. Git keeps them in sync with the server. See [skill setup](docs/DESIGN.md#codex-skills) to use them across projects.

## License

MIT. Some device data is covered by [ST license terms](src/kicad_mcp_server/tools/n6/ST-LICENSE.txt).

# KiCad MCP Server

Connect an MCP client to KiCad to inspect schematics, trace nets, review PCB layouts and run ERC and DRC. Experimental tools can also generate prototype boards.

## Quick start

Install Python 3.10+ and KiCad, then run these commands from the repository root.

```sh
python -m pip install -e .
kicad-cli version
```

Configure your MCP client to launch `kicad-mcp-server` over stdio from the same Python environment. Try asking it to list the components in a saved `.kicad_sch` file.

Board generation requires KiCad 10, its standard libraries and a Python interpreter with `pcbnew`.

[Client setup](docs/CLIENTS.md) · [Usage](docs/USAGE.md) · [Codex skills](docs/DESIGN.md#codex-skills) · [All docs](docs/README.md)

MIT · [Third-party license](src/kicad_mcp_server/tools/n6/ST-LICENSE.txt)

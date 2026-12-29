import json
from pathlib import Path

import pytest
from fastmcp import Client

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools.circuit_blocks import Bypass, Header, Pullups, expand_blocks
from kicad_mcp_server.utils.kicad_cli import get_kicad_version
from kicad_mcp_server.utils.kicad_version import get_kicad_symbol_dir


def test_custom_bus_and_unused_pin():
    header = Header(ref="J1", value="HOST", pins=["DATA", "CLOCK", "VDD", None])
    pair = Pullups(first=7, supply="VDD", sda="DATA", scl="CLOCK", value="10k")
    parts, nets, nc = expand_blocks([header, pair])
    assert nets == {
        "DATA": ["J1.1", "R7.2"],
        "CLOCK": ["J1.2", "R8.2"],
        "VDD": ["J1.3", "R7.1", "R8.1"],
    }
    assert nc == ["J1.4"]
    assert [p.value for p in parts] == ["HOST", "10k", "10k"]


def test_conflicting_blocks():
    header = Header(ref="J1", value="EXT", pins=["SDA", "SCL"])
    pair = Pullups(first=1, supply="VCC", sda="SDA", scl="SCL")
    with pytest.raises(ValueError, match="Duplicate reference"):
        expand_blocks([header, header])
    with pytest.raises(ValueError, match="Unpaired"):
        expand_blocks([header])
    with pytest.raises(ValueError, match="pull-up"):
        expand_blocks([pair, pair])
    with pytest.raises(ValueError, match="distinct supply"):
        expand_blocks([Bypass(ref="C1", supply="GND", ground="GND")])


async def test_i2c_link(tmp_path):
    if not (await get_kicad_version() or "").startswith("10.") or not get_kicad_symbol_dir():
        pytest.skip("Requires KiCad 10 with libraries")
    args = json.loads(
        (Path(__file__).parents[2] / "examples/i2c-link/input.json").read_text(encoding="utf8")
    )
    async with Client(mcp) as client:
        result = await client.call_tool(
            "create_schematic_from_blocks", dict(args, output_dir=str(tmp_path / "sheet"))
        )
    assert result.data["erc_findings"] == 0
    assert result.data["verified_nets"] == 4
    assert len(result.data["parts"]) == 6
    assert result.data["nets"]["SCL"] == ["J1.2", "J2.2", "R2.2"]

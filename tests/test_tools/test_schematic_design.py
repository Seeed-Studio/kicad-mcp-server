"""Schematic generation checks including a native FastMCP round trip."""

import json
from pathlib import Path

import pytest
from fastmcp import Client
from pydantic import ValidationError

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools import schematic_design as design
from kicad_mcp_server.utils.kicad_cli import get_kicad_version


def test_pin_geometry():
    block = '(symbol "X" (symbol "X_1_1" (pin passive line (at -2.54 5.08 0) (number "A1"))))'
    assert design.pin_map(block) == {"A1": (-2.54, -5.08, 0)}
    with pytest.raises(ValueError, match="single-unit"):
        design.pin_map(block.replace("X_1_1", "X_2_1"))


@pytest.mark.parametrize(
    "pins,unused",
    [
        (["J1.1"], []),
        (["J1.1", "J1.1"], []),
        (["J1.1", "J1.2"], ["J1.1"]),
        (["J1.1", "J1.3"], []),
        (["J1.1", "J1.2"], []),
    ],
)
def test_invalid_connections(pins, unused):
    with pytest.raises(ValueError):
        design.connections({"VIN": pins}, unused, {"J1.1", "J1.2", "R1.1"})


def test_no_connect():
    assert design.connections({}, ["U1.1"], {"U1.1"}) == {"U1.1": None}


def test_library_traversal():
    with pytest.raises(ValidationError):
        design.Part(ref="R1", value="1k", symbol="../Device:R", footprint="Resistor_SMD:R")


def test_unexpected_short(tmp_path):
    xml = tmp_path / "test.xml"
    xml.write_text(
        '<export><nets><net name="/short"><node ref="A" pin="1"/><node ref="B" pin="1"/></net></nets></export>'
    )
    with pytest.raises(ValueError, match="connectivity"):
        design.verify(xml, [], {})


async def test_native_divider(tmp_path):
    if not (await get_kicad_version() or "").startswith("10.") or not design.get_kicad_symbol_dir():
        pytest.skip("Requires KiCad 10 and standard libraries")
    source = Path(__file__).parents[2] / "examples/divider/input.json"
    params = json.loads(source.read_text(encoding="utf-8"))
    async with Client(mcp) as client:
        result = await client.call_tool(
            "create_schematic_from_connections", dict(params, output_dir=str(tmp_path / "out"))
        )
    assert result.data["verified_nets"] == 3
    assert result.data["erc_findings"] == 0
    assert Path(result.data["schematic"]).is_file()


async def test_native_led_with_unused_pin(tmp_path):
    if not (await get_kicad_version() or "").startswith("10.") or not design.get_kicad_symbol_dir():
        pytest.skip("Requires KiCad 10 and standard libraries")
    source = Path(__file__).parents[2] / "examples/divider/input.json"
    params = json.loads(source.read_text(encoding="utf-8"))
    parts = [design.Part(**part) for part in params["parts"][:2]]
    parts[0].value = "3V3 NC GND"
    parts[1].value = "330"
    parts.append(
        design.Part(
            ref="D1", symbol="Device:LED", value="RED", footprint="LED_SMD:LED_0603_1608Metric"
        )
    )
    nets = {"3V3": ["J1.1", "R1.1"], "LED_A": ["R1.2", "D1.2"], "GND": ["D1.1", "J1.3"]}
    result = await design.create_schematic_from_connections(
        str(tmp_path / "led"), parts, nets, ["J1.2"]
    )
    assert result["erc_findings"] == 0
    sheet = Path(result["schematic"]).read_text(encoding="utf-8")
    assert "(no_connect" in sheet
    assert '(generator_version "10.' in sheet


@pytest.mark.parametrize("refs", [[], ["J1", "J1"], ["J1", "C9"]])
def test_invalid_section_membership(refs):
    part = design.Part(
        ref="J1", symbol="Connector_Generic:Conn_01x02", value="IN", footprint="Header:Two"
    )
    sections = [design.Section(title="Power", refs=refs)] if refs else []
    with pytest.raises(ValueError, match="each reference"):
        design.section_layout([part], sections, {}, {})


async def test_sectioned_divider(tmp_path):
    if not (await get_kicad_version() or "").startswith("10.") or not design.get_kicad_symbol_dir():
        pytest.skip("Requires KiCad 10 and standard libraries")
    source = Path(__file__).parents[2] / "examples/divider/input.json"
    params = json.loads(source.read_text(encoding="utf-8"))
    params["sections"] = [
        {"title": "Output filter", "refs": ["C1", "J1"], "note": "VOUT on pin 2"},
        {"title": "Divider", "refs": ["R1", "R2"]},
    ]
    async with Client(mcp) as client:
        result = await client.call_tool(
            "create_schematic_from_connections",
            dict(params, output_dir=str(tmp_path / "out"), title="Divider demo"),
        )
    info = result.data
    assert info["verified_nets"] == 3 and info["erc_findings"] == 0
    assert Path(info["pdf"]).read_bytes().startswith(b"%PDF")
    sheet = Path(info["schematic"]).read_text(encoding="utf8")
    assert "Output filter" in sheet and "Divider demo" in sheet and "VOUT on pin 2" in sheet


def test_group_media_by_connection():
    from kicad_mcp_server.tools.xiao_media import carrier

    parts, nets, _, _ = carrier(True, True)
    panels = design.group_by_connections(parts, nets)
    assert len(panels) <= 6
    assert sorted(r for panel in panels for r in panel.refs) == sorted(p.ref for p in parts)
    assert any(set(row.refs) == {"C2", "C5", "U1"} for row in panels)
    assert any(set(row.refs) == {"C1", "MK1", "R3"} for row in panels)
    assert any({"J1", "J2"} <= set(row.refs) for row in panels)
    assert panels == design.group_by_connections(parts[::-1], nets)

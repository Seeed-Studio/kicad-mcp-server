"""N6 template invariants and saved KiCad design checks."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools.n6.design import BALLS, EDGES, IO, design
from kicad_mcp_server.tools.xiao_n6 import create_xiao_n6_prototype


def test_ball_map():
    parts = design()
    assert len(BALLS) == 142
    assert len({ball for _, ball, _ in IO}) == 11
    for net, ball, signal in IO:
        assert signal in BALLS[ball]["signals"]
        assert parts["U1"]["pins"][ball][1] == net
    assert parts["U1"]["pins"]["P13"][1] == "BOOT1"
    assert EDGES == [f"D{i}" for i in range(11)] + ["3V3", "GND", "5V"]


def test_exported_connectivity():
    root = Path(__file__).parents[2] / "examples/XIAO_N6_RevB"
    actual = {
        (node.get("ref"), node.get("pin")): net.get("name")
        for net in ET.parse(root / "net.xml").findall("nets/net")
        for node in net.findall("node")
    }
    for ref, part in design().items():
        for number, (_, expected) in part["pins"].items():
            net = actual[ref, number]
            if expected == "-":
                assert net.startswith("unconnected-")
            else:
                assert net == "/" + expected
    data = json.loads((root / "drc.json").read_text(encoding="utf-8"))
    assert all(not data[k] for k in ["unconnected_items", "violations", "schematic_parity"])


async def test_tool(tmp_path, monkeypatch):
    assert "create_xiao_n6_prototype" in {t.name for t in await mcp.list_tools()}
    monkeypatch.setattr("kicad_mcp_server.tools.xiao_n6.get_kicad_symbol_dir", lambda: tmp_path)
    with pytest.raises(FileExistsError):
        await create_xiao_n6_prototype(str(tmp_path))


def test_c5_debug_layout():
    parts = design()
    for ref, net, x, y in [
        ("TP1", "SWDIO", 7.658436, 1.797116),
        ("TP2", "SWCLK", 10.185376, 1.797116),
        ("TP3", "NRST", 7.658436, 4.337116),
        ("TP7", "GND", 10.185376, 4.337116),
    ]:
        assert parts[ref]["back"] and parts[ref]["xy"] == (x, y)
        assert parts[ref]["pins"]["1"][1] == net


def test_startup_review(tmp_path):
    from kicad_mcp_server.tools.xiao_n6 import startup_review

    file = Path(__file__).parents[2] / "examples/XIAO_N6_RevB/net.xml"
    result = startup_review(file)
    assert result["checked_endpoints"] == 80 and not result["issues"]
    tree = ET.parse(file)
    tree.find(".//net[@name='/PWR_ON']").set("name", "/BROKEN")
    tree.find(".//comp[@ref='R4']/value").text = "0"
    edited = tmp_path / "wrong.xml"
    tree.write(edited)
    issues = startup_review(edited)["issues"]
    assert any("U6.5" in item for item in issues)
    assert any("R4:" in item for item in issues)

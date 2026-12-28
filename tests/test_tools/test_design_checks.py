"""Regression cases for independent electrical and physical review."""

from pathlib import Path

import pytest
from fastmcp import Client

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools.design_checks import compare_exports, evaluate_contacts
from kicad_mcp_server.utils.kicad_python import find_kicad_python

EXAMPLES = Path(__file__).parents[2] / "examples"
A = EXAMPLES / "xiao-n6"
B = EXAMPLES / "XIAO_N6_RevB"


def test_revision_diff():
    result = compare_exports(A / "net.xml", B / "net.xml")
    assert result["same_pin_nets"] and not result["same_exported_circuit"]
    assert {r["reference"] for r in result["part_changes"]} == {"TP1", "TP2", "TP3", "TP7"}


def test_net_change(tmp_path):
    export = tmp_path / "before.xml"
    data = (B / "net.xml").read_text(encoding="utf-8")
    export.write_text(data.replace('name="/SWCLK"', 'name="/WRONG"'), encoding="utf-8")
    result = compare_exports(export, B / "net.xml")
    assert not result["same_pin_nets"]
    assert {p["reference"] for p in result["pin_changes"]} == {"U1", "TP2"}


@pytest.mark.parametrize(
    "change,issue",
    [
        ({"net": "/SWCLK"}, "wrong_net"),
        ({"back": False}, "not_exposed_on_back"),
        ({"exposed": False}, "not_exposed_on_back"),
        ({"x": 10.121564}, "missing"),
        ({"size": [0.85, 0.85]}, "undersized"),
    ],
)
def test_contact_issues(change, issue):
    pad = {
        "x": 7.658436,
        "y": 1.797116,
        "net": "/SWDIO",
        "back": True,
        "exposed": True,
        "size": [1.3, 1.3],
    }
    info = evaluate_contacts({"size": [17.78, 21], "pads": [pad | change]}, 0.05, {})
    assert info["contacts"][0]["issues"] == [issue]


async def test_native_swd():
    if not find_kicad_python():
        pytest.skip("Requires pcbnew")
    async with Client(mcp) as client:
        for folder, expected in [(A, False), (B, True)]:
            path = folder / "XIAO_N6.kicad_pcb"
            saved = path.read_bytes()
            result = await client.call_tool("check_xiao_swd", {"board_path": str(path)})
            assert result.data["matches_c5_debug"] is expected
            assert saved == path.read_bytes()

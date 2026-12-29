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


def test_st_profile_constraints(tmp_path):
    from kicad_mcp_server.tools.design_checks import audit_st_pins, read_st_pins

    file = tmp_path / "part.xml"
    file.write_text("""<Mcu xmlns="urn:st" RefName="M" Package="BGA">
        <Pin Name="PA0" Type="I/O" Position="A1"><Signal Name="ADC"/></Pin>
        <Pin Name="VDD" Type="Power" Position="A2"/>
        <Pin Name="NC" Type="NC" Position="B1"/>
    </Mcu>""")
    profile = read_st_pins(file)
    file.write_text("""<export><components><comp ref="U1"><value>M</value></comp></components><nets>
      <net name="/D0"><node ref="U1" pin="A1" pinfunction="PA0_A1"/></net>
      <net name="/V"><node ref="U1" pin="A2" pinfunction="VDD"/></net>
      <net name="unconnected-X"><node ref="U1" pin="B1" pinfunction="NC"/></net>
    </nets></export>""")
    assert not audit_st_pins(profile, file, "U1", {"/D0": "ADC"}, {"A2": "/V"})["issues"]
    issues = audit_st_pins(profile, file, "U1", {"/D0": "TX", "/D1": "RX"}, {"A2": "/WRONG"})[
        "issues"
    ]
    assert len(issues) == 3
    file.write_text(
        file.read_text().replace("unconnected-X", "/GND").replace('"/V"', '"unconnected-X"')
    )
    assert len(audit_st_pins(profile, file, "U1", {}, {})["issues"]) == 2

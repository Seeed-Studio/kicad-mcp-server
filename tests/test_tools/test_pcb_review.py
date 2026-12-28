"""Review native checks separately from heuristic observations."""

from pathlib import Path

import pytest
from fastmcp import Client

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools.pcb_review import review_pcb_design
from kicad_mcp_server.utils.kicad_cli import get_kicad_version
from kicad_mcp_server.utils.kicad_python import find_kicad_python

DIVIDER = Path(__file__).parents[2] / "examples/divider"


@pytest.mark.parametrize("width", [0, -1, float("nan"), float("inf")])
async def test_invalid_width(width):
    with pytest.raises(ValueError, match="positive"):
        await review_pcb_design(str(DIVIDER / "routed/design.kicad_pcb"), "/GND", {"/VIN": width})


@pytest.mark.parametrize("mode", ["placed", "routed"])
async def test_read_only_review(mode, tmp_path):
    if not (await get_kicad_version() or "").startswith("10.") or not find_kicad_python():
        pytest.skip("Requires KiCad 10 and pcbnew")
    for path in (DIVIDER / mode).glob("design.kicad_*"):
        (tmp_path / path.name).write_bytes(path.read_bytes())

    def snapshot():
        return {p.name: p.read_bytes() for p in tmp_path.iterdir()}

    original = snapshot()
    async with Client(mcp) as client:
        result = await client.call_tool(
            "review_pcb_design",
            {
                "board_path": str(tmp_path / "design.kicad_pcb"),
                "ground_net": "/GND",
                "power_widths_mm": {"/VIN": 0.3},
                "footprint_gap_mm": 10,
            },
        )
    assert snapshot() == original
    info = result.data
    codes = [a["code"] for a in info["advisories"]]
    assert "footprint_gap" in codes
    if mode == "placed":
        assert info["counts"]["unconnected"] == 6 and not info["native_clean"]
        assert codes.count("missing_filled_ground") == 2
        assert "power_track_not_found" in codes
        assert not info["reference_samples"]
    else:
        assert info["native_clean"]
        assert info["tracks_by_net"]["/VIN"]["min_width_mm"] == 0.25
        assert "below_power_width" in codes
        assert set(info["filled_ground_layers"]) == {"F.Cu", "B.Cu"}
        assert 0 < info["missing_reference_samples"] < info["reference_samples"]
        assert {a["inside_pad"] for a in info["advisories"] if a["code"] == "tight_bend"} == {
            True,
            False,
        }
        assert any("J1.2" in a.get("nearby_pads", []) for a in info["advisories"])

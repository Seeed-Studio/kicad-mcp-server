import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools import xiao_media
from kicad_mcp_server.tools.xiao_media import carrier


async def test_media_socket():
    assert "create_xiao_media_carrier" in {t.name for t in await mcp.list_tools()}
    parts, nets, positions = carrier()
    assert len(parts) == 12
    assert round(positions["J2"][0] - positions["J1"][0], 2) == 15.24
    assert positions["J1"][1] == positions["J2"][1]
    assert set(nets["WS"]) == {"J1.2", "J3.3", "J4.4"}
    assert set(nets["BCLK"]) == {"J1.1", "J3.2", "J4.5"}
    assert set(nets["AMP_DIN"]) == {"J2.5", "J4.3"}
    assert all("J1.3" not in pins for pins in nets.values())


@pytest.mark.parametrize("native_clean", [True, False])
async def test_final_review(tmp_path, monkeypatch, native_clean):
    board = tmp_path / "placed.kicad_pcb"
    board.write_text(
        "\n".join(
            f'(type "{side} {layer}")'
            for side in ("Top", "Bottom")
            for layer in ("Solder Mask", "Silk Screen")
        ),
        encoding="utf-8",
    )
    report = {"native_clean": native_clean, "advisories": ["check ground"]}

    async def route(source, destination, ground, widths):
        assert widths == {"/5V": 0.5, "/3V3": 0.5}
        folder = tmp_path / "media" / "carrier"
        folder.mkdir()
        return {"board": str(folder / board.name), "clean": True}

    monkeypatch.setattr(xiao_media, "route_placed_pcb", route)
    for name, result in {
        "create_schematic_from_connections": {"schematic": "sheet", "erc_findings": 0},
        "create_pcb_from_schematic": {"board": str(board)},
        "run_kicad_python": SimpleNamespace(returncode=0),
        "review_pcb_design": report,
    }.items():
        monkeypatch.setattr(xiao_media, name, AsyncMock(return_value=result))
    result = await xiao_media.create_xiao_media_carrier(str(tmp_path / "media"))
    assert result["clean"] is native_clean
    assert result["advisories"] == 1
    assert result["production_ready"] is False
    with open(result["review"], encoding="utf-8") as review:
        assert json.load(review) == report

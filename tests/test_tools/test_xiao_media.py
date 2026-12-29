import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools import xiao_media
from kicad_mcp_server.tools.xiao_media import carrier


async def test_media_socket():
    assert "create_xiao_media_carrier" in {t.name for t in await mcp.list_tools()}
    parts, nets, positions, unused = carrier()
    assert unused == ["J1.3"]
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


async def test_media_capacitor_placement(tmp_path):
    from kicad_mcp_server.utils.kicad_cli import get_kicad_version
    from kicad_mcp_server.utils.kicad_python import find_kicad_python
    from kicad_mcp_server.utils.kicad_version import get_kicad_symbol_dir

    if (
        not (await get_kicad_version() or "").startswith("10.")
        or not find_kicad_python()
        or not get_kicad_symbol_dir()
    ):
        pytest.skip("Requires KiCad 10 with pcbnew and standard libraries")
    folder = tmp_path / "media"
    result = await xiao_media.create_xiao_media_carrier(str(folder), optimize_capacitors=True)
    assert result["clean"]
    report = json.loads((folder / "placed/design.placement.json").read_text(encoding="utf8"))
    ports = json.loads((folder / "ports.json").read_text(encoding="utf8"))
    assert ports["positions"] == report["positions_mm"]
    assert report["capacitor_distances"] == result["capacitor_distances"]
    assert set(report["capacitor_distances"]) == {"C1", "C2", "C3", "C4"}
    for ref, xy in carrier()[2].items():
        if not ref.startswith("C"):
            assert report["positions_mm"][ref] == xy
    for metrics in report["capacitor_distances"].values():
        assert metrics["after_mm"] <= metrics["before_mm"]
        assert metrics["ground_after_mm"] <= metrics["ground_before_mm"]


async def test_onboard_microphone(tmp_path):
    from kicad_mcp_server.utils.kicad_cli import get_kicad_version
    from kicad_mcp_server.utils.kicad_python import find_kicad_python
    from kicad_mcp_server.utils.kicad_version import get_kicad_symbol_dir

    if (
        not (await get_kicad_version() or "").startswith("10.")
        or not find_kicad_python()
        or not get_kicad_symbol_dir()
    ):
        pytest.skip("Requires KiCad 10 with pcbnew and standard libraries")
    root = tmp_path / "revb"
    result = await xiao_media.create_xiao_media_carrier(str(root), onboard_mic=True)
    assert result["clean"] and not result["production_ready"]
    data = json.loads((root / "ports.json").read_text(encoding="utf8"))
    assert "J3" not in data["ports"]
    assert "MK1.6" in data["nets"]["MIC_SD"]
    assert set(data["positions"]) == {p.ref for p in carrier(True)[0]}
    layout = (root / "carrier/design.kicad_pcb").read_text(encoding="utf8")
    assert "np_thru_hole" in layout and "ICS-43434" in layout


def test_audio_block_pin_map():
    parts, nets, positions, unused = carrier(True, True)
    assert "J3" not in positions
    assert len(parts) == len(positions) == 15
    assert set(nets["SPK_P"]) == {"U1.9", "J4.2"}
    assert set(nets["SPK_N"]) == {"U1.10", "J4.1"}
    assert {"U1.17", "U1.3", "U1.11", "U1.15", "C5.2", "C2.2"} <= set(nets["GND"])
    assert {"U1.4", "U1.7", "U1.8", "C5.1", "C2.1"} <= set(nets["5V"])
    assert set(unused) == {"J1.3", "U1.2", "U1.5", "U1.6", "U1.12", "U1.13"}
    assert set(nets["BCLK"]) == {"J1.1", "MK1.4", "U1.16"}
    assert set(nets["WS"]) == {"J1.2", "MK1.1", "U1.14"}


async def test_audio_board(tmp_path):
    from kicad_mcp_server.utils.kicad_cli import get_kicad_version
    from kicad_mcp_server.utils.kicad_python import find_kicad_python
    from kicad_mcp_server.utils.kicad_version import get_kicad_symbol_dir

    if (
        not (await get_kicad_version() or "").startswith("10.")
        or not find_kicad_python()
        or not get_kicad_symbol_dir()
    ):
        pytest.skip("Requires KiCad 10 with pcbnew and standard libraries")
    root = tmp_path / "audio"
    result = await xiao_media.create_xiao_media_carrier(
        str(root), onboard_mic=True, onboard_amp=True
    )
    assert result["clean"] and not result["production_ready"]
    for stage in ("sheet", "placed", "carrier"):
        assert (root / stage / "MediaAudio.kicad_sym").is_file()
        assert (root / stage / "sym-lib-table").is_file()
    review = json.loads((root / "carrier/review.json").read_text(encoding="utf8"))
    assert review["native_clean"]
    assert review["tracks_by_net"]["/5V"]["min_width_mm"] >= 0.5
    for net in ("/SPK_P", "/SPK_N"):
        assert 0 < review["tracks_by_net"][net]["length_mm"] < 12


def test_panel_address_and_power():
    from kicad_mcp_server.tools.circuit_blocks import (
        Header,
        PanelKeys,
        ProtectedRail,
        SettingsMemory,
        expand_blocks,
    )

    _, nets, nc = expand_blocks(
        [
            Header(ref="J1", value="J6", pins=["SDA", "SCL", "3V3", "GND"]),
            PanelKeys(),
            SettingsMemory(),
            ProtectedRail(),
        ]
    )
    assert set(nets["3V3"]) == {"J1.3", "F1.1"}
    assert {"U1.8", "U2.16", "F1.2", "D1.1"} <= set(nets["VCC"])
    assert {"U1.1", "U1.2", "U1.3", "U1.7", "U2.1", "U2.2", "U2.3"} <= set(nets["GND"])
    assert set(nets["SDA"]) == {"J1.1", "U1.5", "U2.15"}
    assert set(nets["SCL"]) == {"J1.2", "U1.6", "U2.14"}
    assert set(nets["KEY1"]) == {"U2.4", "SW1.1", "R1.2"}
    assert len(nc) == 7


def test_firmware_panel(monkeypatch):
    import runpy
    import sys
    import time
    from pathlib import Path
    from unittest.mock import Mock

    monkeypatch.setitem(sys.modules, "machine", Mock())
    monkeypatch.setattr(time, "sleep_ms", lambda _: None, raising=False)
    script = Path(__file__).resolve().parents[2] / "examples/XIAO_Media/rev-b-panel/bringup.py"
    fw = runpy.run_path(str(script))
    bus = Mock()
    bus.scan.return_value = [0x20, 0x50]
    bus.readfrom_mem.side_effect = [bytes(16), b"\x02"]
    fw["panel"](bus, polls=1)
    assert [c.args for c in bus.writeto_mem.call_args_list] == [
        (0x20, 1, b"\x00"),
        (0x20, 3, b"\x03"),
    ]
    bus.scan.return_value = []
    with pytest.raises(OSError):
        fw["panel"](bus)


def test_resource_conflicts():
    _, nets, _, _ = carrier(True, True)
    check = xiao_media.check_xiao_media_resources
    assert not check(nets)["issues"]
    assert not check(nets)["power_inputs_complete"]
    report = check(
        nets,
        {"D9": "MISO", "D2": "CS"},
        {"5V": {"amp": 400}, "3V3": {"panel": 30}},
        {"5V": 300, "3V3": 50},
    )
    assert report["margin_ma"] == {"5V": -100, "3V3": 20}
    assert len(report["issues"]) == 3
    with pytest.raises(ValueError):
        check(nets, available_ma={"3V3": float("nan")})

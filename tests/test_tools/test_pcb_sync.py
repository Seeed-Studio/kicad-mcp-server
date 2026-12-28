"""Placement policy and native board generation."""

from itertools import combinations
from pathlib import Path

import pytest
from fastmcp import Client

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools import pcb_sync
from kicad_mcp_server.tools._place_board import placement
from kicad_mcp_server.utils.kicad_cli import get_kicad_version
from kicad_mcp_server.utils.kicad_python import find_kicad_python


def test_placement_geometry():
    sizes = {"J1": (4, 10), **{f"R{i}": (4, 3) for i in range(10)}}
    groups = [{"J1", "R7"}, {"R2", "R3"}]
    boxes = placement(sizes, groups, 30, 20)
    assert list(boxes)[:2] == ["J1", "R7"]
    assert boxes == placement(dict(reversed(list(sizes.items()))), groups, 30, 20)
    assert boxes["J1"][0] == 1.5
    for x, y, w, h in boxes.values():
        assert 1.5 <= x <= 28.5 - w and 1.5 <= y <= 18.5 - h
    for (x, y, w, h), (u, v, a, b) in combinations(boxes.values(), 2):
        assert x + w + 1 <= u or u + a + 1 <= x or y + h + 1 <= v or v + b + 1 <= y


def test_net_affinity():
    sizes = {"J1": (3, 3), "R1": (3, 3), "R2": (3, 3)}
    a = placement(sizes, [{"J1", "R1"}], 25, 20)
    b = placement(sizes, [{"J1", "R2"}], 25, 20)
    assert a["R1"] == b["R2"] and a["R2"] == b["R1"]


def test_no_space():
    with pytest.raises(ValueError, match="No placement"):
        placement({"J1": (4, 10)}, [], 10, 10)


@pytest.mark.parametrize("size", [float("nan"), float("inf"), 0, 301])
async def test_bad_size(tmp_path, size):
    sch = tmp_path / "a.kicad_sch"
    sch.touch()
    with pytest.raises(ValueError, match="dimensions"):
        await pcb_sync.create_pcb_from_schematic(str(sch), str(tmp_path / "out"), size)
    assert not (tmp_path / "out").exists()


async def test_no_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(pcb_sync, "get_kicad_symbol_dir", lambda: tmp_path)
    sch = tmp_path / "a.kicad_sch"
    sch.write_text("original")
    with pytest.raises(FileExistsError):
        await pcb_sync.create_pcb_from_schematic(str(sch), str(tmp_path))
    assert sch.read_text() == "original"


@pytest.mark.parametrize(
    "example,pads,unconnected", [("indicator/indicator", 6, 3), ("divider/generated/design", 9, 6)]
)
async def test_native_placement(tmp_path, example, pads, unconnected):
    if (
        not (await get_kicad_version() or "").startswith("10.")
        or not find_kicad_python()
        or not pcb_sync.get_kicad_symbol_dir()
    ):
        pytest.skip("Requires KiCad 10 with pcbnew and standard libraries")
    sch = Path(__file__).parents[2] / "examples" / (example + ".kicad_sch")
    original = sch.read_bytes()
    async with Client(mcp) as client:
        result = await client.call_tool(
            "create_pcb_from_schematic",
            {"schematic_path": str(sch), "output_dir": str(tmp_path / "new board")},
        )
    info = result.data
    assert info["parity"] == info["violations"] == 0, info
    assert info["pads"] == pads and info["nets"] == 3
    assert info["unconnected"] == unconnected and not info["routed"]
    board = Path(info["board"])
    assert board.is_file() and board.with_suffix(".kicad_pro").is_file()
    assert board.with_suffix(".kicad_sch").read_bytes() == sch.read_bytes() == original

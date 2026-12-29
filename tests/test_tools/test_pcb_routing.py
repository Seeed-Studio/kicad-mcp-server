"""Grid routing tests and KiCad board readback."""

import json
from pathlib import Path
from shutil import copyfile

import pytest
from fastmcp import Client

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools import pcb_routing
from kicad_mcp_server.tools._grid_router import corners, search
from kicad_mcp_server.utils.kicad_cli import get_kicad_version, run_kicad_cli
from kicad_mcp_server.utils.kicad_python import find_kicad_python, run_kicad_python

BOARD = Path(__file__).parents[2] / "examples/divider/placed/design.kicad_pcb"


def test_diagonal():
    path = search((0, 0, 0), (4, 4, 0), (4, 4), [set(), set()], set())
    assert corners(path) == [(0, 0, 0), (4, 4, 0)]


def test_detour():
    path = search((0, 0, 0), (4, 0, 0), (4, 4), [{(2, 0)}, set()], set())
    assert (2, 0, 0) not in path
    assert all(z == 0 for _, _, z in path)


def test_cannot_cut_corner():
    with pytest.raises(ValueError, match="No legal"):
        search((0, 0, 0), (1, 1, 0), (1, 1), [{(0, 1), (1, 0)}, set()], {(0, 0)})


def test_layer_change():
    path = search(
        (0, 2, 0), (10, 2, 0), (10, 4), [{(5, y) for y in range(5)}, set()], {(0, 2), (10, 2)}
    )
    assert (5, 2, 1) in path
    assert sum(a[2] != b[2] for a, b in zip(path, path[1:], strict=False)) == 2


def test_ground_penalty_avoids_long_opposite_layer_obstacle():
    obstacle = {(x, 0) for x in range(2, 29)}
    args = ((0, 0, 0), (30, 0, 0), (30, 2), [set(), obstacle], set())
    assert all(y == 0 for _, y, _ in search(*args))
    assert all((x, y) not in obstacle for x, y, _ in search(*args, ground_penalty=4))


def test_plated_endpoints_cross_barrier_without_drilling():
    blocked = [{(2, 0)}, set()]
    no_via = {(x, 0) for x in range(5)}
    args = ((0, 0, 0), (4, 0, 0), (4, 0), blocked, no_via)
    with pytest.raises(ValueError, match="No legal"):
        search(*args, plated={(0, 0)})
    path = search(*args, plated={(0, 0), (4, 0)})
    assert corners(path) == [(0, 0, 0), (0, 0, 1), (4, 0, 1), (4, 0, 0)]


async def test_existing_output(tmp_path):
    with pytest.raises(FileExistsError):
        await pcb_routing.route_placed_pcb(str(BOARD), str(tmp_path))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("width", [0.24, 0.66, float("nan"), float("inf")])
async def test_invalid_width(tmp_path, width):
    with pytest.raises(ValueError, match="widths"):
        await pcb_routing.route_placed_pcb(
            str(BOARD), str(tmp_path / "out"), "/GND", {"/VIN": width}
        )
    assert not list(tmp_path.iterdir())


async def test_net_width_readback(tmp_path):
    await require_kicad()
    from kicad_mcp_server.tools.pcb_review import review_pcb_design

    widths = {"/VIN": 0.5}
    result = await pcb_routing.route_placed_pcb(str(BOARD), str(tmp_path / "out"), "/GND", widths)
    assert result["net_widths_mm"] == widths
    report = await review_pcb_design(result["board"], "/GND", widths)
    assert report["native_clean"]
    assert report["tracks_by_net"]["/VIN"]["min_width_mm"] == 0.5
    assert report["tracks_by_net"]["/VOUT"]["min_width_mm"] == 0.25


async def require_kicad():
    if not (await get_kicad_version() or "").startswith("10.") or not find_kicad_python():
        pytest.skip("Requires KiCad 10 and pcbnew")


async def test_route_divider(tmp_path):
    await require_kicad()
    original = BOARD.read_bytes()
    async with Client(mcp) as client:
        result = await client.call_tool(
            "route_placed_pcb",
            {
                "board_path": str(BOARD),
                "output_dir": str(tmp_path / "new board"),
                "ground_net": "/GND",
            },
        )
    info = result.data
    assert info["clean"] and info["tracks"] > 0, info
    assert Path(info["board"]).read_text(encoding="utf-8").count("(filled_polygon") >= 2
    assert BOARD.read_bytes() == original


# Add a synthetic full-height top-layer barrier in the empty strip right of J1.
# This exercises actual PCB_VIA writes without changing the schematic or pads.
BARRIER = """
import runpy,sys
router=runpy.run_path(sys.argv[1])
original=router["search"]
def barrier(start,goal,limits,blocked,no_via,plated,ground_penalty):
    blocked[0].update((41,y) for y in range(limits[1]+1))
    return original(start,goal,limits,blocked,no_via,plated,ground_penalty)
router["route"].__globals__["search"]=barrier
router["route"](sys.argv[2],"")
"""


async def test_native_via(tmp_path):
    await require_kicad()
    board = tmp_path / BOARD.name
    for suffix in [".kicad_pcb", ".kicad_sch", ".kicad_pro"]:
        copyfile(BOARD.with_suffix(suffix), board.with_suffix(suffix))
    worker = Path(pcb_routing.__file__).with_name("_grid_router.py")
    result = await run_kicad_python(["-c", BARRIER, str(worker), str(board)])
    assert result.returncode == 0, result.stderr
    assert board.read_text(encoding="utf-8").count("(via\n") >= 2
    report = tmp_path / "check.json"
    result = await run_kicad_cli(
        ["pcb", "drc", "--schematic-parity", "--format", "json", "-o", str(report), str(board)]
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(report.read_text(encoding="utf-8"))
    assert (
        not data["violations"] and not data["unconnected_items"] and not data["schematic_parity"]
    ), data

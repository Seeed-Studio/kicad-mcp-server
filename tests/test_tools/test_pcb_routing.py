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


def test_escape_avoids_right_angle_when_space_permits():
    blocked = [{(1, 0)}, set()]
    path = search((0, 0, 0), (4, 0, 0), (4, 7), blocked, set())
    for a, b, c in zip(path, path[1:], path[2:], strict=False):
        assert (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) > 0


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


def test_retry_preserves_priority_and_rolls_back():
    from kicad_mcp_server.tools._grid_router import RoutingError, plan_with_retries

    def plan(name, fixed):
        if name == "GND" and len(fixed) == 3 or name == "A" and "GND" in fixed:
            raise RoutingError(name, (0, 0, 0), (1, 0, 0), "blocked")
        return [[(0, 0, 0)]], tuple(fixed), None

    plans, repairs = plan_with_retries(["CLK", "A", "B", "GND"], ["CLK"], plan)
    assert repairs == [{"blocked": "GND", "rerouted": "B", "attempt": 2}]
    assert plans["A"][1] == ("CLK",)
    assert plans["B"][1] == ("CLK", "A", "GND")


def test_stitch_clearance_and_fill():
    from kicad_mcp_server.tools._grid_router import stitch_site

    assert stitch_site((0, 0), set(), {(6, 0)}, (20, 20), lambda xy: xy[1] == 0) == (7, 0)
    assert stitch_site((0, 0), {(10, 0)}, set(), (20, 20), lambda xy: True) is None
    assert stitch_site((0, 0), set(), set(), (20, 20), lambda xy: False) is None


async def test_stitch_requires_ground(tmp_path):
    with pytest.raises(ValueError, match="stitching"):
        await pcb_routing.route_placed_pcb(str(BOARD), str(tmp_path / "out"), stitch_limit=2)


async def test_media_retry_and_stitch_readback(tmp_path):
    await require_kicad()
    source = BOARD.parents[2] / "XIAO_Media/placed/design.kicad_pcb"
    result = await pcb_routing.route_placed_pcb(
        str(source),
        str(tmp_path / "trial"),
        "/GND",
        {"/3V3": 0.5, "/5V": 0.5},
        ["/BCLK", "/WS"],
        "compact",
        stitch_limit=3,
    )
    assert result["clean"]
    assert result["repairs"] and result["repairs"][0]["blocked"] == "/GND"
    assert len(result["stitches"]) == 3
    check = """
import json,sys,pcbnew as p
board=p.LoadBoard(sys.argv[1])
zones={z.GetLayer():z for z in board.Zones() if z.GetNetname()=="/GND"}
vias=[t for t in board.GetTracks() if isinstance(t,p.PCB_VIA) and t.GetNetname()=="/GND"]
for entry in json.loads(sys.argv[2]):
    xy=p.VECTOR2I_MM(*entry["ground_mm"])
    assert any(tuple(t.GetPosition())==tuple(xy) for t in vias)
    assert all(zones[layer].HitTestFilledArea(layer,xy) for layer in (p.F_Cu,p.B_Cu))
"""
    readback = await run_kicad_python(
        ["-c", check, result["board"], json.dumps(result["stitches"])]
    )
    assert readback.returncode == 0, readback.stderr


def test_retry_budget_exhaustion():
    from kicad_mcp_server.tools._grid_router import RoutingError, plan_with_retries

    attempts = []

    def plan(name, fixed):
        if name == "GND":
            attempts.append(tuple(fixed))
            raise RoutingError(name, (0, 0, 0), (1, 0, 0), "blocked")
        return [[(0, 0, 0)]], None, None

    with pytest.raises(RoutingError, match="GND: blocked"):
        plan_with_retries(["A", "B", "C", "D", "E", "GND"], [], plan)
    assert len(attempts) == 5  # Initial search and four retries.
    assert all("E" in nets for nets in attempts)


def test_inner_routing():
    blocked = [{(3, 0)}, {(3, 0)}, set(), {(3, 0)}]
    path = search((0, 0, 0), (6, 0, 0), (6, 0), blocked, set())
    assert (3, 0, 2) in path
    assert path[-1] == (6, 0, 0)


def test_promote_stackup():
    from kicad_mcp_server.tools._grid_router import expand_stackup

    source = (
        Path(__file__).resolve().parents[2] / "examples/XIAO_Media/rev-b-panel/design.kicad_pcb"
    )
    text = source.read_text(encoding="utf8")
    for count in (4, 6):
        updated = expand_stackup(text, count)
        assert updated.count('(layer "dielectric ') == count - 1
        assert updated.count('(type "copper")') == count
        assert updated.count('(color "Black")') == 2
    with pytest.raises(ValueError, match="Custom stackup"):
        expand_stackup(text.replace("1.51)", "1.50)"), 4)


@pytest.mark.parametrize("vertical", [False, True])
def test_pair_tuning(vertical):
    import math

    from kicad_mcp_server.tools._grid_router import pair_geometry

    endpoints = {"P": [(0, 0), (40, 0)], "N": [(0, 4), (38, 4)]}
    if vertical:
        endpoints = {n: [pt[::-1] for pt in pts] for n, pts in endpoints.items()}

    def length(path):
        return sum(math.dist(a, b) for a, b in zip(path, path[1:], strict=False))

    paths, skew = pair_geometry(endpoints, 0.25, 0.25)
    assert skew == pytest.approx(2)
    assert length(paths["N"]) == pytest.approx(length(paths["P"]))
    assert paths["N"][0] == endpoints["N"][0]
    assert paths["N"][-1] == endpoints["N"][-1]
    with pytest.raises(ValueError, match="two pads"):
        pair_geometry({"P": [(0, 0)], "N": endpoints["N"]}, 0.25, 0.25)
    with pytest.raises(ValueError, match="Crossed"):
        pair_geometry({"P": [(0, 0), (40, 4)], "N": [(0, 4), (40, 0)]}, 0.25, 0.25)


async def test_four_layer_pair_repair(tmp_path):
    if not (await get_kicad_version() or "").startswith("10.") or not find_kicad_python():
        pytest.skip("Needs KiCad 10")
    source = Path(__file__).resolve().parents[2] / "examples/pair-repair/placed/design.kicad_pcb"
    before = source.read_bytes()
    result = await pcb_routing.route_placed_pcb(
        str(source),
        str(tmp_path / "pair"),
        "/GND",
        copper_layers=4,
        differential_pair=("/DATA_P", "/DATA_N"),
    )
    assert source.read_bytes() == before
    assert result["clean"]
    assert result["pair"]["final_skew_mm"] < 0.001
    assert 14 < result["pair"]["coverage"]["/DATA_N"]["parallel_mm"] < 15
    assert result["pair"]["attempts"][0]["violations"] > 0
    assert result["pair"]["attempts"][-1]["violations"] == 0
    assert result["tracks_per_layer"]["In1.Cu"] == 0
    assert result["tracks_per_layer"]["In2.Cu"] > 0


def test_dogbone_limits():
    from kicad_mcp_server.tools._grid_router import dogbone_site

    def array(pitch, radius):
        return {(i * pitch, j * pitch): radius for i in range(-1, 2) for j in range(-1, 2)}

    site = dogbone_site((0, 0), array(1.27, 0.375), [])
    assert site == (0.635, 0.635)
    assert dogbone_site((0, 0), array(1.27, 0.375), [site]) != site
    with pytest.raises(ValueError, match="pitch"):
        dogbone_site((0, 0), array(0.5, 0.12), [])
    with pytest.raises(ValueError, match="clearance"):
        dogbone_site((0, 0), array(1, 0.3), [])


async def test_bga_breakout(tmp_path):
    await require_kicad()
    from kicad_mcp_server.utils.kicad_version import get_kicad_symbol_dir

    library = get_kicad_symbol_dir()
    if not library:
        pytest.skip("Needs standard footprints")
    script = tmp_path / "fanout.py"
    board = tmp_path / "test.kicad_pcb"
    script.write_text(
        """
import sys,pcbnew as p
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import _grid_router
lib=Path(sys.argv[2])
b=p.BOARD()
corners=[(0,0),(40,0),(40,25),(0,25)]
for a,c in zip(corners,corners[1:]+corners[:1]):
 edge=p.PCB_SHAPE(b)
 edge.SetShape(p.SHAPE_T_SEGMENT)
 edge.SetLayer(p.Edge_Cuts)
 edge.SetStart(p.VECTOR2I_MM(*a))
 edge.SetEnd(p.VECTOR2I_MM(*c))
 b.Add(edge)
net=p.NETINFO_ITEM(b,"TEST")
b.Add(net)
for ref,group,model,x,pin in [
 ("U1","Package_BGA","BGA-25_6.35x6.35mm_Layout5x5_P1.27mm",12,"C3"),
 ("J1","Connector_PinHeader_2.54mm","PinHeader_1x02_P2.54mm_Vertical",30,"1")]:
 fp=p.FootprintLoad(str(lib/(group+".pretty")),model)
 fp.SetReference(ref)
 fp.SetFPIDAsString(group+":"+model)
 fp.SetPosition(p.VECTOR2I_MM(x,12))
 b.Add(fp)
 for pad in fp.Pads():
  if pad.GetNumber()==pin: pad.SetNet(net)
assert p.SaveBoard(sys.argv[3],b)
_grid_router.route(sys.argv[3],"",bga_json='{"U1":["C3"]}')
""",
        encoding="utf8",
    )
    result = await run_kicad_python(
        [
            str(script),
            str(Path(pcb_routing.__file__).parent),
            str(library.parent / "footprints"),
            str(board),
        ]
    )
    assert not result.returncode, result.stderr
    info = json.loads(board.with_suffix(".routing.json").read_text())
    assert info["bga_sites_mm"]["U1"]["C3"] == pytest.approx([12.635, 12.635])
    assert info["vias"] == 1
    report = tmp_path / "drc.json"
    result = await run_kicad_cli(["pcb", "drc", "--format", "json", "-o", str(report), str(board)])
    assert not result.returncode
    data = json.loads(report.read_text(encoding="utf8"))
    assert not data["unconnected_items"]
    assert not data["violations"], [v["type"] for v in data["violations"]]

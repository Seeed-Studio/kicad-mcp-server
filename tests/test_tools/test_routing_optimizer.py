import json
from pathlib import Path

import pytest

from kicad_mcp_server.tools import pcb_routing as routing


@pytest.mark.parametrize(
    "objective,expected",
    [("gap_fraction", "coverage"), ("vias", "compact"), ("length_mm", "compact")],
)
async def test_compare(tmp_path, monkeypatch, objective, expected):
    async def route(board, folder, ground, widths, priority, strategy, stitch_limit):
        assert priority == ["/CLK"]
        Path(folder).mkdir()
        return {"board": str(Path(folder) / "design.kicad_pcb"), "clean": True}

    async def review(board, ground, widths):
        strategy = Path(board).parent.name
        gaps, vias = {"balanced": (0, 0), "compact": (12, 1), "coverage": (4, 3)}[strategy]
        return {
            "reference_samples": 100,
            "missing_reference_samples": gaps,
            "vias": vias,
            "native_clean": True,
            "counts": {},
            "filled_ground_layers": ["F.Cu", "B.Cu"],
            "tracks_by_net": {"/CLK": {"length_mm": vias + 1}},
            "advisories": [{"code": "below_power_width"}] if strategy == "balanced" else [],
        }

    monkeypatch.setattr(routing, "route_placed_pcb", route)
    monkeypatch.setattr(routing, "review_pcb_design", review)
    result = await routing.optimize_pcb_routing(
        "input", str(tmp_path / "out"), "/GND", {"/VIN": 0.5}, ["/CLK"], objective
    )
    assert result["selected"] == expected
    assert result["candidates"][0]["blockers"] == ["below_power_width"]
    assert json.loads(Path(result["report"]).read_text(encoding="utf8")) == result
    assert all(Path(c["review"]).is_file() for c in result["candidates"])


async def test_all_failed(tmp_path, monkeypatch):
    async def fail(*args):
        raise RuntimeError("no path")

    monkeypatch.setattr(routing, "route_placed_pcb", fail)
    result = await routing.optimize_pcb_routing("input", str(tmp_path / "out"), "/GND")
    assert result["board"] is result["selected"] is None
    assert len(result["candidates"]) == 3
    assert all(c["blockers"] for c in result["candidates"])


def test_no_sampling_or_native_failure():
    report = {
        "reference_samples": 0,
        "missing_reference_samples": 0,
        "vias": 1,
        "native_clean": False,
        "counts": {"erc": 1},
        "filled_ground_layers": ["F.Cu"],
        "tracks_by_net": {},
        "advisories": [],
    }
    metrics = routing._metrics(report)
    assert metrics["gap_fraction"] is None
    assert set(metrics["blockers"]) == {
        "no_reference_samples",
        "native_checks",
        "incomplete_ground_fill",
    }


@pytest.mark.parametrize("nets", [["/GND"], ["/CLK", "/CLK"], [" "]])
async def test_priority_validation(tmp_path, nets):
    with pytest.raises(ValueError, match="Priority"):
        await routing.route_placed_pcb("input", str(tmp_path / "out"), "/GND", priority_nets=nets)


def test_net_limits_and_bends():
    review = {
        "reference_samples": 10,
        "missing_reference_samples": 1,
        "vias": 2,
        "native_clean": True,
        "counts": {},
        "filled_ground_layers": ["F.Cu", "B.Cu"],
        "tracks_by_net": {"/5V": {"length_mm": 21.5}},
        "advisories": [{"code": "tight_bend", "inside_pad": inside} for inside in (False, True)],
    }
    metrics = routing._metrics(review, {"/5V": 21.5})
    assert metrics["blockers"] == []
    assert metrics["tight_bends"] == 2 and metrics["outside_bends"] == 1
    assert metrics["net_lengths_mm"] == {"/5V": 21.5}
    assert routing._metrics(review, {"/5V": 21, "/VIN": 30})["blockers"] == [
        "length_exceeded:/5V",
        "missing_track:/VIN",
    ]


@pytest.mark.parametrize("limit", [0, -1, float("inf"), float("nan")])
async def test_invalid_length_limit(tmp_path, limit):
    with pytest.raises(ValueError, match="length limits"):
        await routing.optimize_pcb_routing(
            "input", str(tmp_path / "out"), "/GND", max_net_lengths_mm={"/5V": limit}
        )
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("reserved", [[(-1, 0, 4, 2)], [(3, 4, 0, 1)], [(3, 4, 1, float("nan"))]])
async def test_invalid_placement_keepout(tmp_path, reserved):
    with pytest.raises(ValueError, match="reserved rectangles"):
        await routing.optimize_pcb_routing(
            "input",
            str(tmp_path / "out"),
            "/GND",
            capacitor_targets={"C1": "U1.2"},
            reserved_mm=reserved,
        )
    assert not (tmp_path / "out").exists()


async def test_layout_combinations_fail_closed(tmp_path, monkeypatch):
    async def route(board, folder, ground, widths, priority, strategy, stitch_limit, **options):
        assert options["reserved_mm"] == [(1, 2, 3, 4)]
        name = options["placement_mode"]
        Path(folder).mkdir()
        return {
            "board": str(Path(folder) / "design.kicad_pcb"),
            "clean": name != "rotate",
            "capacitor_distances": {
                "C1": {
                    "after_mm": {"rotate": 1, "translate": 2, "original": 4}[name],
                    "ground_after_mm": 1,
                }
            },
        }

    async def review(board, ground, widths):
        return {
            "reference_samples": 10,
            "missing_reference_samples": 1,
            "native_clean": True,
            "vias": 1,
            "counts": {},
            "filled_ground_layers": ["F.Cu", "B.Cu"],
            "advisories": [],
            "tracks_by_net": {"/5V": {"length_mm": 10 if "compact" in board else 20}},
        }

    monkeypatch.setattr(routing, "route_placed_pcb", route)
    monkeypatch.setattr(routing, "review_pcb_design", review)
    result = await routing.optimize_pcb_routing(
        "input",
        str(tmp_path / "out"),
        "/GND",
        objective="pad_distance_mm",
        max_net_lengths_mm={"/5V": 15},
        capacitor_targets={"C1": "J1.1"},
        reserved_mm=[(1, 2, 3, 4)],
        compare_all=True,
    )
    assert len({c["variant"] for c in result["candidates"]}) == 9
    assert result["selected"] == "translate-compact"


async def test_real_capacitor_rotation(tmp_path):
    from kicad_mcp_server.utils.kicad_cli import get_kicad_version
    from kicad_mcp_server.utils.kicad_python import find_kicad_python, run_kicad_python

    if not (await get_kicad_version() or "").startswith("10.") or not find_kicad_python():
        pytest.skip("Requires KiCad 10 with pcbnew")
    source = Path(__file__).parents[2] / "examples/XIAO_Media/placed/design.kicad_pcb"
    original = source.read_bytes()
    result = await routing.route_placed_pcb(
        str(source),
        str(tmp_path / "out"),
        "/GND",
        {"/5V": 0.5, "/3V3": 0.5},
        strategy="compact",
        capacitor_targets={"C1": "J3.1", "C2": "J4.1", "C3": "J5.1", "C4": "J6.3"},
        placement_mode="rotate",
        reserved_mm=[(20, 0, 20, 22)],
    )
    assert result["clean"] and source.read_bytes() == original
    rows = result["capacitor_distances"]
    assert any(row["rotation_deg"] for row in rows.values())
    for row in rows.values():
        assert row["after_mm"] <= row["before_mm"]
        assert row["ground_after_mm"] <= row["ground_before_mm"]
    check = """
import json,pcbnew as p,sys
old=p.LoadBoard(sys.argv[1])
new=p.LoadBoard(sys.argv[2])
expected=json.loads(sys.argv[3])
before={f.GetReference():f for f in old.GetFootprints()}
for f in new.GetFootprints():
    ref=f.GetReference()
    previous=before[ref]
    angle=(f.GetOrientationDegrees()-previous.GetOrientationDegrees())%360
    assert angle==expected.get(ref,{}).get("rotation_deg",0)
    if ref not in expected:
        assert tuple(f.GetPosition())==tuple(previous.GetPosition())
"""
    readback = await run_kicad_python(["-c", check, str(source), result["board"], json.dumps(rows)])
    assert readback.returncode == 0, readback.stderr


async def test_match_and_bend_gate(tmp_path, monkeypatch):
    async def route(board, folder, *args):
        Path(folder).mkdir()
        return {"board": folder, "clean": True}

    async def review(board, *args):
        mode = Path(board).name
        return {
            "reference_samples": 10,
            "missing_reference_samples": int(mode == "compact"),
            "vias": 1,
            "native_clean": True,
            "counts": {},
            "filled_ground_layers": ["F.Cu", "B.Cu"],
            "tracks_by_net": {
                "P": {"length_mm": 4},
                "N": {"length_mm": 6 if mode == "balanced" else 4.1},
            },
            "advisories": [{"code": "tight_bend", "inside_pad": False}]
            if mode == "coverage"
            else [],
        }

    monkeypatch.setattr(routing, "route_placed_pcb", route)
    monkeypatch.setattr(routing, "review_pcb_design", review)
    result = await routing.optimize_pcb_routing(
        "input",
        str(tmp_path / "new"),
        "GND",
        matched_nets=["P", "N"],
        max_skew_mm=0.1,
        max_outside_bends=0,
    )
    assert result["selected"] == "compact"
    assert result["candidates"][0]["blockers"] == ["skew_exceeded"]
    assert result["candidates"][2]["blockers"] == ["outside_bends_exceeded"]
    result = await routing.optimize_pcb_routing(
        "input", str(tmp_path / "none"), "GND", matched_nets=["P", "X"], max_skew_mm=0.1
    )
    assert result["selected"] is None

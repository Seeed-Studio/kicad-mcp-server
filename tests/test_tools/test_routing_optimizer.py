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

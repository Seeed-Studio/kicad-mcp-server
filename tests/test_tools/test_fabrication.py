from pathlib import Path

import pytest

from kicad_mcp_server.tools.fabrication import check_reports, export_fabrication_bundle, plot_layers


def test_stack():
    root = Path(__file__).resolve().parents[2] / "examples"
    assert plot_layers(root / "XIAO_N6_RevB/XIAO_N6.kicad_pcb")[:6] == [
        "F.Cu",
        "In1.Cu",
        "In2.Cu",
        "In3.Cu",
        "In4.Cu",
        "B.Cu",
    ]
    assert len(plot_layers(root / "XIAO_Media/rev-b-audio/design.kicad_pcb")) == 9


def test_gate():
    erc = {"sheets": [{"violations": []}]}
    drc = {"violations": [], "unconnected_items": [], "schematic_parity": []}
    check_reports(erc, drc)
    for key in drc:
        with pytest.raises(ValueError, match=key):
            check_reports(erc, {**drc, key: [{}]})
    with pytest.raises(ValueError, match="ERC"):
        check_reports({"sheets": [{"violations": [{}]}]}, drc)


async def test_keep_output(tmp_path):
    board = tmp_path / "design.kicad_pcb"
    board.touch()
    with pytest.raises(ValueError, match="unused"):
        await export_fabrication_bundle(str(board), str(tmp_path))


def test_pair_overlap():
    from kicad_mcp_server.tools.fabrication import parallel_coverage

    line = [((0, 0), (10, 0), 0.2, "F.Cu")]
    mates = [
        ((6, 0.4), (1, 0.4), 0.2, "F.Cu"),
        ((3, 0.4), (7, 0.4), 0.2, "F.Cu"),
        ((0, 0.4), (10, 0.4), 0.2, "B.Cu"),
        ((0, 0.9), (10, 0.9), 0.2, "F.Cu"),
    ]
    assert parallel_coverage(line, mates, 0.19, 0.21) == {
        "total_mm": 10,
        "parallel_mm": 6,
        "outside_mm": 4,
    }


async def test_rule_guard(tmp_path):
    from kicad_mcp_server.tools.fabrication import check_routing_constraints

    board = tmp_path / "input.kicad_pcb"
    board.touch()
    for names in (["A", "A"], ["A", "B"], ["'", "B"]):
        with pytest.raises(ValueError):
            await check_routing_constraints(
                str(board), str(tmp_path / "copy"), names, "test", 0.1, 0.1, 0.2
            )
    assert not (tmp_path / "copy").exists()


async def test_pair_export_gate(tmp_path):
    board = tmp_path / "board.kicad_pcb"
    board.touch()
    board.with_suffix(".routing.json").write_text('{"pair":{"budget_ok":false}}')
    with pytest.raises(ValueError, match="uncoupled"):
        await export_fabrication_bundle(str(board), str(tmp_path / "export"))

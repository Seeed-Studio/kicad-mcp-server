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

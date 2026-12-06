"""Differential pair detection in analyze_pcb_signal_integrity.

KiCad's router pairs nets whose names end in +/- or P/N, optionally followed
by digits or underscores (USB_D+/USB_D-, HDMI_CLKP/HDMI_CLKN, TX_P0/TX_N0).
_detect_diff_pairs only knew underscore suffixes such as _P/_N and _DP/_DN,
so the most common pair on a board, USB D+/D-, was never reported.
"""

from pathlib import Path

import pytest

from kicad_mcp_server.parsers.pcb_parser import PCBParser
from kicad_mcp_server.tools import pcb
from kicad_mcp_server.tools.pcb import _detect_diff_pairs


@pytest.mark.parametrize(
    "p, n, pair_name",
    [
        ("USB_D+", "USB_D-", "USB_D"),
        ("/USB_D+", "/USB_D-", "/USB_D"),  # net in a sub-sheet
        ("HDMI_CLKP", "HDMI_CLKN", "HDMI_CLK"),
        ("TX_P0", "TX_N0", "TX_0"),
        ("D+_1", "D-_1", "D_1"),
    ],
)
def test_kicad_suffixes_are_paired(p: str, n: str, pair_name: str) -> None:
    assert _detect_diff_pairs({p, n, "GND"}) == [(pair_name, p, n)]


@pytest.mark.parametrize(
    "p, n, pair_name",
    [
        ("CLK_P", "CLK_N", "CLK"),
        ("USB_DP", "USB_DN", "USB"),
        ("ETH_TXP", "ETH_TXN", "ETH"),
    ],
)
def test_underscore_suffixes_are_unchanged(p: str, n: str, pair_name: str) -> None:
    assert _detect_diff_pairs({p, n}) == [(pair_name, p, n)]


@pytest.mark.parametrize(
    "nets",
    [
        {"USB_D+"},  # no partner
        {"A+", "B-"},  # different stems
        {"P", "N"},  # no stem at all
        {"VCCP", "GND"},
        {"+5V", "-5V"},  # sign at the front, not the end
    ],
)
def test_names_that_are_not_pairs(nets: set) -> None:
    assert _detect_diff_pairs(nets) == []


def test_order_is_stable() -> None:
    nets = {"USB_D+", "USB_D-", "HDMI_CLKP", "HDMI_CLKN", "CLK_P", "CLK_N"}

    assert _detect_diff_pairs(nets) == [
        ("CLK", "CLK_P", "CLK_N"),
        ("HDMI_CLK", "HDMI_CLKP", "HDMI_CLKN"),
        ("USB_D", "USB_D+", "USB_D-"),
    ]


BOARD = """(kicad_pcb (version 20250114) (generator "pcbnew")
  (segment (start 10 10) (end 30 10) (width 0.2) (layer "F.Cu") (net "/USB_D+") (uuid "a"))
  (segment (start 10 10.4) (end 31 10.4) (width 0.2) (layer "F.Cu") (net "/USB_D-") (uuid "b"))
  (segment (start 0 0) (end 5 0) (width 0.5) (layer "F.Cu") (net "GND") (uuid "c"))
)
"""


async def test_signal_integrity_reports_usb_pair(tmp_path: Path, monkeypatch) -> None:
    board = tmp_path / "usb.kicad_pcb"
    board.write_text(BOARD, encoding="utf-8")
    # The text parser, so the test does not depend on pcbnew being installed.
    monkeypatch.setattr(pcb, "_get_parser", lambda path: PCBParser(path))

    report = await pcb.analyze_pcb_signal_integrity(str(board))

    assert "## Differential Pair Analysis" in report
    assert "| /USB_D | /USB_D+ | /USB_D- | 20.000 mm | 21.000 mm | 1.000 mm | ❌ Mismatch |" in report

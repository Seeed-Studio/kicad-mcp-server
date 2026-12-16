"""The schematic parser reads items placed at negative coordinates (#26).

KiCad writes a negative X or Y for anything left of or above the sheet
origin. The coordinate regexes used to match only ``[\\d.]+``, so such an
item was dropped (symbols fell back to (0, 0), sheets, wires and junctions
disappeared) or, for labels, picked up the ``(at ...)`` of a later item.
"""

from pathlib import Path

import pytest

from kicad_mcp_server.parsers.schematic_parser import SchematicParser

# KiCad 9 layout: one field per line, tab indented.
SCHEMATIC = """(kicad_sch
\t(version 20250114)
\t(generator "eeschema")
\t(generator_version "9.0")
\t(uuid "00000000-0000-0000-0000-000000000001")
\t(paper "A4")
\t(lib_symbols)
\t(junction
\t\t(at -12.7 -5.08)
\t\t(diameter 0)
\t\t(color 0 0 0 0)
\t\t(uuid "00000000-0000-0000-0000-000000000010")
\t)
\t(wire
\t\t(pts
\t\t\t(xy -25.4 -5.08) (xy -12.7 -5.08)
\t\t)
\t\t(stroke
\t\t\t(width 0)
\t\t\t(type default)
\t\t)
\t\t(uuid "00000000-0000-0000-0000-000000000011")
\t)
\t(wire
\t\t(pts
\t\t\t(xy -12.7 -5.08) (xy 10.16 -5.08)
\t\t)
\t\t(stroke
\t\t\t(width 0)
\t\t\t(type default)
\t\t)
\t\t(uuid "00000000-0000-0000-0000-000000000012")
\t)
\t(label "NEG_LABEL"
\t\t(at -25.4 -5.08 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t)
\t\t(uuid "00000000-0000-0000-0000-000000000020")
\t)
\t(global_label "NEG_GLOBAL"
\t\t(shape input)
\t\t(at -30.48 12.7 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t)
\t\t(uuid "00000000-0000-0000-0000-000000000021")
\t)
\t(hierarchical_label "NEG_HIER"
\t\t(shape output)
\t\t(at 5.08 -15.24 180)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t)
\t\t(uuid "00000000-0000-0000-0000-000000000022")
\t)
\t(symbol
\t\t(lib_id "Device:R")
\t\t(at -20.32 -10.16 0)
\t\t(unit 1)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(uuid "00000000-0000-0000-0000-000000000030")
\t\t(property "Reference" "R1"
\t\t\t(at -18.0 -10.16 0)
\t\t)
\t\t(property "Value" "10k"
\t\t\t(at -18.0 -8.0 0)
\t\t)
\t)
\t(symbol
\t\t(lib_id "power:GND")
\t\t(at -12.7 -2.54 0)
\t\t(unit 1)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(uuid "00000000-0000-0000-0000-000000000031")
\t\t(property "Reference" "#PWR01"
\t\t\t(at -12.7 3.81 0)
\t\t)
\t\t(property "Value" "GND"
\t\t\t(at -12.7 0 0)
\t\t)
\t)
\t(symbol
\t\t(lib_id "Device:C")
\t\t(at 40.64 30.48 0)
\t\t(unit 1)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(uuid "00000000-0000-0000-0000-000000000032")
\t\t(property "Reference" "C1"
\t\t\t(at 43.0 30.48 0)
\t\t)
\t\t(property "Value" "100n"
\t\t\t(at 43.0 33.0 0)
\t\t)
\t)
\t(sheet
\t\t(at -50.8 -25.4)
\t\t(size 20.32 10.16)
\t\t(uuid "00000000-0000-0000-0000-000000000040")
\t\t(property "Sheetname" "Power"
\t\t\t(at -50.8 -26.0 0)
\t\t)
\t\t(property "Sheetfile" "power.kicad_sch"
\t\t\t(at -50.8 -14.6 0)
\t\t)
\t)
)
"""


@pytest.fixture
def parser(tmp_path: Path) -> SchematicParser:
    path = tmp_path / "neg.kicad_sch"
    path.write_text(SCHEMATIC, encoding="utf-8")
    return SchematicParser(str(path))


def test_symbol_position_keeps_negative_coordinates(parser: SchematicParser) -> None:
    r1 = parser.get_component_by_reference("R1")

    assert r1 is not None
    assert r1.position == (-20.32, -10.16)


def test_positive_symbol_is_unchanged(parser: SchematicParser) -> None:
    c1 = parser.get_component_by_reference("C1")

    assert c1 is not None
    assert c1.position == (40.64, 30.48)


@pytest.mark.parametrize(
    "name, kind, position",
    [
        ("NEG_LABEL", "local", (-25.4, -5.08)),
        ("NEG_GLOBAL", "global", (-30.48, 12.7)),
        ("NEG_HIER", "hierarchical", (5.08, -15.24)),
        ("GND", "power", (-12.7, -2.54)),
    ],
)
def test_net_labels_keep_their_own_position(
    parser: SchematicParser, name: str, kind: str, position: tuple
) -> None:
    nets = {n["name"]: n for n in parser._parse_file()["nets"]}

    assert name in nets
    assert nets[name]["type"] == kind
    assert nets[name]["position"] == position


def test_sheet_at_negative_coordinates_is_found(parser: SchematicParser) -> None:
    sheets = parser.get_sheets()

    assert sheets == [{"name": "Power", "file": "power.kicad_sch"}]


def test_wires_and_junctions_at_negative_coordinates(parser: SchematicParser) -> None:
    network = parser.build_wire_network()

    assert set(network) == {(-25.4, -5.08), (-12.7, -5.08), (10.16, -5.08)}
    # The junction at (-12.7, -5.08) joins both wires.
    assert set(network[(-12.7, -5.08)]) == {(-25.4, -5.08), (10.16, -5.08)}

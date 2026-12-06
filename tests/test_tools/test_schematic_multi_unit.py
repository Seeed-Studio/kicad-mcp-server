"""A multi-unit symbol on one sheet is reported once.

KiCad stores each unit of a multi-unit symbol (U1A, U1B, ...) as its own
symbol block with the same reference. get_components(recursive=True) merged
them, but the default call listed U1 once per unit, so
list_schematic_components counted it several times and get_symbol_details
showed only the pins of the first unit.
"""

from pathlib import Path

import pytest

from kicad_mcp_server.parsers.schematic_parser import SchematicParser
from kicad_mcp_server.tools import schematic


def _symbol(reference: str, lib_id: str, value: str, unit: int, pins: list, x: float) -> str:
    pin_blocks = "".join(
        f'\t\t(pin "{p}"\n\t\t\t(uuid "00000000-0000-0000-0000-{reference}{unit}{p:0>6}")\n\t\t)\n'
        for p in pins
    )
    return (
        "\t(symbol\n"
        f'\t\t(lib_id "{lib_id}")\n'
        f"\t\t(at {x} 50 0)\n"
        f"\t\t(unit {unit})\n"
        "\t\t(in_bom yes)\n"
        "\t\t(on_board yes)\n"
        "\t\t(dnp no)\n"
        f'\t\t(property "Reference" "{reference}"\n\t\t\t(at {x} 45 0)\n\t\t)\n'
        f'\t\t(property "Value" "{value}"\n\t\t\t(at {x} 47 0)\n\t\t)\n'
        f"{pin_blocks}"
        "\t)\n"
    )


@pytest.fixture
def opamp_sheet(tmp_path: Path) -> Path:
    lm358 = "Amplifier_Operational:LM358"
    content = (
        "(kicad_sch\n"
        "\t(version 20250114)\n"
        '\t(generator "eeschema")\n'
        "\t(lib_symbols)\n"
        + _symbol("U1", lm358, "LM358", 1, ["1", "2", "3"], 50)
        + _symbol("R1", "Device:R", "10k", 1, ["1", "2"], 20)
        + _symbol("U1", lm358, "LM358", 2, ["5", "6", "7"], 80)
        + _symbol("U1", lm358, "LM358", 3, ["4", "8"], 110)
        + ")\n"
    )
    path = tmp_path / "opamp.kicad_sch"
    path.write_text(content, encoding="utf-8")
    return path


def test_units_are_one_component_with_all_pins(opamp_sheet: Path) -> None:
    components = SchematicParser(str(opamp_sheet)).get_components()

    assert [c.reference for c in components] == ["U1", "R1"]
    u1 = components[0]
    assert [p["number"] for p in u1.pins] == ["1", "2", "3", "5", "6", "7", "4", "8"]
    # The first unit's position is kept, as before.
    assert u1.position == (50.0, 50.0)


def test_recursive_result_is_unchanged(opamp_sheet: Path) -> None:
    parser = SchematicParser(str(opamp_sheet))

    flat = [(c.reference, [p["number"] for p in c.pins]) for c in parser.get_components()]
    recursive = [
        (c.reference, [p["number"] for p in c.pins])
        for c in parser.get_components(recursive=True)
    ]

    assert flat == recursive


async def test_list_schematic_components_counts_the_part_once(opamp_sheet: Path) -> None:
    report = await schematic.list_schematic_components(str(opamp_sheet))

    assert "Total: 2 component(s)" in report
    assert report.count("| U1 | LM358 |") == 1


async def test_symbol_details_lists_pins_of_every_unit(opamp_sheet: Path) -> None:
    report = await schematic.get_symbol_details(str(opamp_sheet), "U1")

    for pin in ("1", "2", "3", "4", "5", "6", "7", "8"):
        assert f"| {pin} |" in report

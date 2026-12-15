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


@pytest.fixture
def unannotated_sheet(tmp_path: Path) -> Path:
    """Resistors and an opamp before annotation: the references are "R?" and "U?".

    The reference alone does not tell a unit of a symbol from another part.
    """
    lm358 = "Amplifier_Operational:LM358"
    content = (
        "(kicad_sch\n"
        "\t(version 20250114)\n"
        '\t(generator "eeschema")\n'
        "\t(lib_symbols)\n"
        + _symbol("R?", "Device:R", "10k", 1, ["1", "2"], 20)
        + _symbol("R?", "Device:R", "10k", 1, ["1", "2"], 40)
        + _symbol("R?", "Device:R", "10k", 1, ["1", "2"], 60)
        + _symbol("U?", lm358, "LM358", 1, ["1", "2", "3"], 80)
        + _symbol("U?", lm358, "LM358", 2, ["5", "6", "7"], 100)
        + ")\n"
    )
    path = tmp_path / "unannotated.kicad_sch"
    path.write_text(content, encoding="utf-8")
    return path


class TestUnannotatedSymbols:
    def test_each_part_stays_separate(self, unannotated_sheet: Path) -> None:
        components = SchematicParser(str(unannotated_sheet)).get_components()

        # The three "R?" are three parts. The two "U?" are the units of one
        # opamp: the same symbol and different unit numbers.
        assert [c.position[0] for c in components] == [20.0, 40.0, 60.0, 80.0]

    def test_recursive_view_counts_the_same_parts(self, unannotated_sheet: Path) -> None:
        # Before: the merge by reference made the three "R?" one component.
        parser = SchematicParser(str(unannotated_sheet))
        flat = [(c.reference, c.position[0]) for c in parser.get_components()]
        recursive = [(c.reference, c.position[0]) for c in parser.get_components(recursive=True)]

        assert flat == recursive

    async def test_list_counts_each_part(self, unannotated_sheet: Path) -> None:
        report = await schematic.list_schematic_components(str(unannotated_sheet))

        assert "Total: 4 component(s)" in report


def test_one_reference_on_several_library_symbols_is_one_part(tmp_path: Path) -> None:
    # Older designs have one library symbol per unit, all with the same
    # reference (for example the 74LS125 of the KiCad demo "sonde xilinx").
    # KiCad lists the reference once in the netlist.
    gate = "sonde_xilinx:74LS125_1"
    power = "sonde_xilinx:74LS125"
    content = (
        "(kicad_sch\n"
        "\t(version 20250114)\n"
        '\t(generator "eeschema")\n'
        "\t(lib_symbols)\n"
        + _symbol("U1", gate, "74LS125", 1, ["1", "2", "3"], 20)
        + _symbol("U1", power, "74LS125", 4, ["7", "14"], 40)
        + ")\n"
    )
    path = tmp_path / "units_as_symbols.kicad_sch"
    path.write_text(content, encoding="utf-8")

    components = SchematicParser(str(path)).get_components()

    assert len(components) == 1
    assert components[0].position == (20.0, 50.0)  # the first block
    assert [p["number"] for p in components[0].pins] == ["1", "2", "3", "7", "14"]

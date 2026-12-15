"""Regression tests for hierarchical (multi-sheet) schematic parsing.

Real designs keep most components in sub-sheets while the netlist is exported
from the root with full hierarchy — the parser must offer a recursive view
that matches, otherwise netlist-cross-referencing tools see zero components.
"""

from pathlib import Path

from kicad_mcp_server.parsers.schematic_parser import SchematicParser

FIXTURES = Path(__file__).parent.parent / "fixtures" / "hier"
MULTIUNIT = Path(__file__).parent.parent / "fixtures" / "multiunit"


def make_root_parser() -> SchematicParser:
    return SchematicParser(str(FIXTURES / "root.kicad_sch"))


class TestHierarchicalParsing:
    def test_flat_root_returns_only_local_components(self):
        refs = [c.reference for c in make_root_parser().get_components()]
        assert refs == ["R1"]

    def test_recursive_includes_subsheet_components(self):
        refs = {c.reference for c in make_root_parser().get_components(recursive=True)}
        assert refs == {"R1", "C9"}

    def test_missing_subsheet_is_tolerated(self):
        # root.kicad_sch also references missing.kicad_sch; the parse must
        # still return the real components, not raise or return nothing.
        refs = {c.reference for c in make_root_parser().get_components(recursive=True)}
        assert "R1" in refs and "C9" in refs

    def test_subsheet_component_metadata_is_preserved(self):
        comps = {c.reference: c for c in make_root_parser().get_components(recursive=True)}
        assert comps["C9"].value == "100nF"
        assert comps["C9"].footprint == "Capacitor_SMD:C_0603_1608Metric"

    def test_get_sheets_exposes_hierarchy(self):
        sheets = {s["name"]: s["file"] for s in make_root_parser().get_sheets()}
        assert sheets["Power"] == "child.kicad_sch"
        assert sheets["Ghost"] == "missing.kicad_sch"


class TestUnitsOfOneSymbolAcrossSheets:
    """U1 has unit 1 on the root sheet and units 2 and 3 on the sub-sheet.

    Each sheet also holds unannotated resistors, which all have the reference
    "R?": they are different parts, not units of one symbol.
    """

    def _components(self, recursive: bool) -> list:
        parser = SchematicParser(str(MULTIUNIT / "root.kicad_sch"))
        return parser.get_components(recursive=recursive)

    def test_flat_view_lists_the_blocks_of_the_sheet(self):
        # Only unit 1 of U1 is on the root sheet, and both "R?" of it.
        assert [(c.reference, c.position[0]) for c in self._components(False)] == [
            ("U1", 50.0),
            ("R?", 20.0),
            ("R?", 80.0),
        ]

    def test_recursive_view_reports_the_part_once_with_all_pins(self):
        u1 = [c for c in self._components(True) if c.reference == "U1"]
        assert len(u1) == 1
        # The pins of all three units; the position is that of the first unit.
        assert [p["number"] for p in u1[0].pins] == ["1", "2", "3", "5", "6", "7", "4", "8"]
        assert u1[0].position == (50.0, 50.0)

    def test_unannotated_parts_are_not_merged(self):
        # Before: the merge by reference made the three "R?" one component in
        # the recursive view, so the schematic had 2 parts instead of 4.
        resistors = [c.position[0] for c in self._components(True) if c.reference == "R?"]
        assert resistors == [20.0, 80.0, 120.0]
        assert len(self._components(True)) == 4

    def test_flat_view_is_stable_when_called_after_the_recursive_view(self):
        # The merge must not change the blocks of the parsed sheet.
        self._components(True)
        assert len(self._components(False)) == 3

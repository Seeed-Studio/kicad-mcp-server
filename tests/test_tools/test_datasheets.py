import pytest

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools.datasheets import extract_datasheet_constraints, extract_rows


def test_evidence_limits():
    rows = extract_rows(
        """VCC 1 2 3
Symbol Min. Typ. Max. Unit
VCC(1) Input 1.1 1.2 1.3 V
VCCIO Output 2 3 4 V
VCC No units 2 3 4
VCC Wrong order 2 1 3 V
VCC Disjoint condition
Table 2.
VCC 1 2 3 V
""",
        ["VCC"],
        7,
    )
    assert len(rows) == 6
    assert rows[1]["values"] == {"min": 1.1, "typ": 1.2, "max": 1.3}
    assert rows[1]["unit"] == "V"
    assert rows[2]["unit"] is None
    assert all(rows[i]["values"] is None for i in (0, 3, 4, 5))
    assert all(row["page"] == 7 for row in rows)


async def test_pdf_tool(tmp_path):
    assert "extract_datasheet_constraints" in {t.name for t in await mcp.list_tools()}
    file = tmp_path / "blank.pdf"
    file.touch()
    with pytest.raises(ValueError):
        extract_datasheet_constraints(str(file), [0], ["VDD"])
    writer = pytest.importorskip("pypdf").PdfWriter()
    writer.add_blank_page(width=120, height=120)
    writer.write(str(file))
    result = extract_datasheet_constraints(str(file), [1], ["VDD"])
    assert result["unmatched"] == ["VDD"]
    assert result["no_text"] == [1] and result["requires_review"]
    assert not result["verified"]

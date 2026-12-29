"""Indicator generator regression checks."""

import xml.etree.ElementTree as ET

import pytest

from kicad_mcp_server.server import mcp
from kicad_mcp_server.tools import indicator
from kicad_mcp_server.utils.kicad_cli import get_kicad_version
from kicad_mcp_server.utils.kicad_python import find_kicad_python


async def test_no_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(indicator, "get_kicad_symbol_dir", lambda: tmp_path)
    existing = tmp_path / "indicator.kicad_sch"
    existing.write_text("original")
    with pytest.raises(FileExistsError):
        await indicator.create_led_indicator(str(tmp_path))
    assert existing.read_text() == "original"


async def test_registered_indicator():
    assert "create_led_indicator" in {tool.name for tool in await mcp.list_tools()}


async def test_indicator_native(tmp_path):
    if not (await get_kicad_version() or "").startswith("10."):
        pytest.skip("Requires KiCad 10")
    if not find_kicad_python() or not indicator.get_kicad_symbol_dir():
        pytest.skip("Requires pcbnew and KiCad libraries")
    folder = tmp_path / "LED board"
    result = await indicator.create_led_indicator(str(folder))
    assert result["clean"], result
    for ext in ("kicad_pro", "kicad_sch", "kicad_pcb"):
        assert (folder / f"indicator.{ext}").stat().st_size
    assert '(generator_version "10.' in (folder / "indicator.kicad_sch").read_text(encoding="utf-8")
    tree = ET.parse(folder / "indicator.xml")
    assert {n.get("name") for n in tree.findall("nets/net")} == {"/3V3", "/LED_A", "/GND"}
    assert len(tree.findall("nets/net/node")) == 6

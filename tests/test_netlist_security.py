"""Regression tests for NetlistParser CWE-776 XML entity expansion and path canonicalization."""

import tempfile
import unittest
from pathlib import Path

from kicad_mcp_server.parsers.netlist_parser import NetlistParser


class TestNetlistParserSecurity(unittest.TestCase):
    def test_valid_netlist_parses_cleanly(self) -> None:
        xml = """<?xml version="1.0" encoding="UTF-8"?>
<export version="E">
  <components>
    <comp ref="U1">
      <value>ESP32-S3</value>
      <footprint>RF_Module:ESP32-S3</footprint>
      <libsource lib="RF_Module" part="ESP32-S3"/>
    </comp>
  </components>
  <nets>
    <net code="1" name="GND">
      <node ref="U1" pin="1"/>
    </net>
  </nets>
</export>
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "board.XML"
            p.write_text(xml, encoding="utf-8")
            parser = NetlistParser(str(p))
            data = parser._parse_file()
            self.assertIn("U1", data["components"])
            self.assertIn("GND", data["nets"])

    def test_blocks_billion_laughs_dtd_entity_expansion(self) -> None:
        evil_xml = """<?xml version="1.0"?>
<!DOCTYPE lolz [
  <!ENTITY lol "lol">
  <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
]>
<export><components/><nets/></export>
"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "evil.xml"
            p.write_text(evil_xml, encoding="utf-8")
            parser = NetlistParser(str(p))
            with self.assertRaises(ValueError):
                parser._parse_file()

    def test_rejects_non_xml_extension(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "notes.txt"
            p.write_text("<export/>", encoding="utf-8")
            with self.assertRaises(ValueError):
                NetlistParser(str(p))


if __name__ == "__main__":
    unittest.main()

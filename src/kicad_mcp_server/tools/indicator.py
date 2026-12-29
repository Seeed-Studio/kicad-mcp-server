"""Build a new LED indicator project and verify it with native KiCad tools."""

import json
from pathlib import Path
from uuid import uuid4

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_python import decode_python_output, run_kicad_python
from ..utils.kicad_version import get_kicad_symbol_dir
from .schematic_editor import (
    _convert_symbol_to_lib_symbols_format,
    _extract_symbol_from_kicad_sym,
)

# Coordinates are on the 1.27 mm schematic grid. D1 pin 1 is the cathode.
PARTS = [
    (
        "J1",
        "Connector_Generic",
        "Conn_01x02",
        "3V3 IN",
        "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
        160.02,
        88.9,
        0,
    ),
    ("R1", "Device", "R", "330", "Resistor_SMD:R_0603_1608Metric", 132.08, 96.52, 0),
    ("D1", "Device", "LED", "RED", "LED_SMD:LED_0603_1608Metric", 143.51, 104.14, 180),
]


def schematic_text(symbols: Path) -> str:
    root = uuid4()
    definitions, items = [], []
    for ref, library, name, value, footprint, x, y, angle in PARTS:
        block = _extract_symbol_from_kicad_sym(symbols / f"{library}.kicad_sym", name)
        if not block:
            raise ValueError(f"Missing symbol {library}:{name}")
        definitions.append(_convert_symbol_to_lib_symbols_format(block, library, name))
        tx = x + 5.08 if ref != "D1" else x
        ty = y - 1.27 if ref != "D1" else y + 3.81
        items.append(f'''(symbol (lib_id "{library}:{name}") (at {x} {y} {angle}) (unit 1)
          (in_bom yes) (on_board yes) (uuid "{uuid4()}")
          (property "Reference" "{ref}" (at {tx} {ty} 0) (effects (font (size 1.27 1.27))))
          (property "Value" "{value}" (at {tx} {ty + 2.54} 0) (effects (font (size 1.27 1.27))))
          (property "Footprint" "{footprint}" (at {x} {y} 0) (effects (font (size 1 1)) (hide yes)))
          (pin "1" (uuid "{uuid4()}")) (pin "2" (uuid "{uuid4()}"))
          (instances (project "indicator" (path "/{root}" (reference "{ref}") (unit 1)))))''')
    for points in [
        [(154.94, 88.9), (132.08, 88.9), (132.08, 92.71)],
        [(132.08, 100.33), (132.08, 104.14), (139.7, 104.14)],
        [(147.32, 104.14), (152.4, 104.14), (152.4, 91.44), (154.94, 91.44)],
    ]:
        for (x, y), (u, v) in zip(points, points[1:], strict=False):
            items.append(f'(wire (pts (xy {x} {y}) (xy {u} {v})) (uuid "{uuid4()}"))')
    for label, x, y in [("3V3", 132.08, 88.9), ("LED_A", 132.08, 104.14), ("GND", 147.32, 104.14)]:
        items.append(
            f'(label "{label}" (at {x} {y} 0) (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid "{uuid4()}"))'
        )
    return f'''(kicad_sch (version 20260101) (generator "eeschema") (uuid "{root}")
        (paper "A4") (lib_symbols {" ".join(definitions)})
        {" ".join(items)} (sheet_instances (path "/" (page "1"))))'''


async def cli(*args: str | Path) -> None:
    result = await run_kicad_cli(list(map(str, args)))
    if result.returncode:
        raise RuntimeError(decode_output(result.stderr or result.stdout))


@mcp.tool()
async def create_led_indicator(output_dir: str) -> dict:
    """Create a new 3.3 V LED demo directory with schematic, routed PCB and ERC/DRC reports.

    Requires KiCad 10 with standard libraries. Never replaces an existing directory.
    Failed builds leave diagnostic files in the new directory.
    """
    symbols = get_kicad_symbol_dir()
    if not symbols:
        raise FileNotFoundError("KiCad symbol libraries not found")
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    sch = folder / "indicator.kicad_sch"
    pcb = folder / "indicator.kicad_pcb"
    net = folder / "indicator.xml"
    sch.write_text(schematic_text(symbols), encoding="utf-8")
    await cli("sch", "upgrade", "--force", sch)
    await cli("sch", "export", "netlist", "--format", "kicadxml", "-o", net, sch)
    backend = Path(__file__).with_name("_indicator_board.py")
    result = await run_kicad_python(
        [str(backend), str(net), str(symbols.parent / "footprints"), str(pcb)]
    )
    if result.returncode:
        raise RuntimeError(decode_python_output(result.stderr or result.stdout))
    counts = {}
    for kind, check, path, flags in [
        ("sch", "erc", sch, []),
        ("pcb", "drc", pcb, ["--schematic-parity"]),
    ]:
        report = folder / f"{check}.json"
        await cli(kind, check, "--format", "json", *flags, "-o", report, path)
        data = json.loads(report.read_text(encoding="utf-8"))
        if kind == "sch":
            violations = [v for sheet in data["sheets"] for v in sheet["violations"]]
        else:
            violations = data["violations"]
            counts["unconnected"] = len(data["unconnected_items"])
            counts["parity"] = len(data["schematic_parity"])
        counts[check] = len(violations)
    return {"directory": str(folder), "clean": not any(counts.values()), "findings": counts}

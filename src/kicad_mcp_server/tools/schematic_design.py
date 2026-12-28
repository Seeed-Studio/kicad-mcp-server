"""Generate single-sheet schematics from explicit component and pin lists."""

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sexpdata import loads

from ..parsers.sexpr import quote
from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_version import get_kicad_symbol_dir
from .schematic_editor import _convert_symbol_to_lib_symbols_format, _extract_symbol_from_kicad_sym

LIB_ID = r"^[A-Za-z0-9_][A-Za-z0-9_.+-]*:[A-Za-z0-9_+.,()-]+$"


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(pattern=r"^[A-Z]+[1-9][0-9]*$")
    symbol: str = Field(pattern=LIB_ID)
    value: str = Field(min_length=1, max_length=48, pattern=r"^[^\r\n\x00]+$")
    footprint: str = Field(pattern=LIB_ID)


def children(node, name):
    return [v for v in node if isinstance(v, list) and v and str(v[0]) == name]


def pin_map(block: str) -> dict:
    tree = loads(block)
    pins = {}
    if children(tree, "extends"):
        raise ValueError("Inherited symbols are not supported")
    for unit in children(tree, "symbol"):
        if not re.search(r"_[01]_[01]$", unit[1]):
            raise ValueError("Only single-unit symbols without alternate styles are supported")
        for pin in children(unit, "pin"):
            number = str(children(pin, "number")[0][1])
            if number in pins:
                raise ValueError(f"Duplicate pin {number}")
            _, x, y, angle = children(pin, "at")[0]
            pins[number] = (x, -y, angle)
    if not pins:
        raise ValueError("Symbol has no pins")
    return pins


def connections(nets, no_connect, expected):
    assigned = {}
    for name, endpoints in nets.items():
        if not re.fullmatch(r"[A-Za-z0-9_+.-]{1,24}", name) or len(endpoints) < 2:
            raise ValueError(f"Invalid net {name!r}: use a simple name and at least two pins")
        for key in endpoints:
            if key in assigned:
                raise ValueError(f"Repeated pin {key}")
            assigned[key] = name
    for key in no_connect:
        if key in assigned:
            raise ValueError(f"Repeated pin {key}")
        assigned[key] = None
    if set(assigned) != expected:
        raise ValueError(
            f"Unknown pins {sorted(assigned.keys() - expected)}, missing pins {sorted(expected - assigned.keys())}"
        )
    return assigned


def render(parts, nets, no_connect, symbols):
    if not 1 <= len(parts) <= 12 or len({p.ref for p in parts}) != len(parts):
        raise ValueError("Use 1–12 components with unique references")
    definitions, pins, pads = {}, {}, {}
    for part in parts:
        if part.symbol not in definitions:
            library, name = part.symbol.split(":")
            block = _extract_symbol_from_kicad_sym(symbols / f"{library}.kicad_sym", name)
            if not block:
                raise ValueError(f"Missing symbol {part.symbol}")
            definitions[part.symbol] = _convert_symbol_to_lib_symbols_format(block, library, name)
            pins[part.symbol] = pin_map(block)
        if part.footprint not in pads:
            library, name = part.footprint.split(":")
            path = symbols.parent / "footprints" / f"{library}.pretty" / f"{name}.kicad_mod"
            pads[part.footprint] = {
                str(p[1]) for p in children(loads(path.read_text(encoding="utf-8")), "pad") if p[1]
            }
        if pads[part.footprint] != pins[part.symbol].keys():
            raise ValueError(f"{part.ref}: footprint pads do not match symbol pin numbers")
    assigned = connections(
        nets, no_connect, {f"{p.ref}.{n}" for p in parts for n in pins[p.symbol]}
    )
    root = uuid4()
    items = []
    for i, part in enumerate(parts):
        x, y = 50.8 + 60.96 * (i % 4), 43.18 + 53.34 * (i // 4)
        # Keep annotations above horizontal signals (e.g. LED anode).
        tx, ty = x + 7.62, y
        if any(a == 180 for _, _, a in pins[part.symbol].values()):
            tx = x
            ty = y + min(0, *(dy for _, dy, _ in pins[part.symbol].values())) - 6.35
        entries = []
        for number, (dx, dy, angle) in pins[part.symbol].items():
            if abs(dx) > 16 or abs(dy) > 15:
                raise ValueError(f"{part.ref} exceeds the automatic layout cell")
            key = f"{part.ref}.{number}"
            entries.append(f'(pin {quote(number)} (uuid "{uuid4()}"))')
            start = f"{x + dx:.6f} {y + dy:.6f}"
            if assigned[key] is None:
                items.append(f'(no_connect (at {start}) (uuid "{uuid4()}"))')
                continue
            # Library pin angle points into the body. Extend in the opposite direction.
            ux, uy = {0: (-1, 0), 90: (0, 1), 180: (1, 0), 270: (0, -1)}[angle]
            end = f"{x + dx + ux * 3.81:.6f} {y + dy + uy * 3.81:.6f}"
            items.append(f'(wire (pts (xy {start}) (xy {end})) (uuid "{uuid4()}"))')
            justify = "right" if angle in (0, 90) else "left"
            items.append(
                f'(label {quote(assigned[key])} (at {end} {(angle + 180) % 360}) (effects (font (size 1 1)) (justify {justify} bottom)) (uuid "{uuid4()}"))'
            )
        items.append(f'''(symbol (lib_id {quote(part.symbol)}) (at {x:.3f} {y:.3f} 0) (unit 1)
          (in_bom yes) (on_board yes) (uuid "{uuid4()}")
          (property "Reference" {quote(part.ref)} (at {tx:.3f} {ty - 1.27:.3f} 0) (effects (font (size 1.27 1.27))))
          (property "Value" {quote(part.value)} (at {tx:.3f} {ty + 1.27:.3f} 0) (effects (font (size 1.27 1.27))))
          (property "Footprint" {quote(part.footprint)} (at {x:.3f} {y:.3f} 0) (effects (font (size 1 1)) (hide yes)))
          {" ".join(entries)}
          (instances (project "design" (path "/{root}" (reference {quote(part.ref)}) (unit 1)))))''')
    return f'''(kicad_sch (version 20260101) (generator "eeschema") (uuid "{root}")
        (paper "A4") (lib_symbols {" ".join(definitions.values())})
        {" ".join(items)} (sheet_instances (path "/" (page "1"))))'''


def verify(xml, parts, nets):
    tree = ET.parse(xml)
    actual = {
        c.attrib["ref"]: (c.findtext("value"), c.findtext("footprint"))
        for c in tree.findall("components/comp")
    }
    if actual != {p.ref: (p.value, p.footprint) for p in parts}:
        raise ValueError("KiCad exported different component values or footprints")
    routes = {
        n.attrib["name"]: {f"{p.attrib['ref']}.{p.attrib['pin']}" for p in n.findall("node")}
        for n in tree.findall("nets/net")
    }
    connected = {k: v for k, v in routes.items() if len(v) > 1}
    if connected != {"/" + k: set(v) for k, v in nets.items()}:
        raise ValueError(f"KiCad connectivity differs from request: {routes}")


@mcp.tool()
async def create_schematic_from_connections(
    output_dir: str,
    parts: list[Part],
    nets: dict[str, list[str]],
    no_connect: list[str] | None = None,
) -> dict:
    """Generate a new KiCad 10 A4 sheet, XML netlist and ERC report in a new directory.

    Use 1-12 small single-unit standard library parts. Example part:
    {"ref":"R1","symbol":"Device:R","value":"330","footprint":"Resistor_SMD:R_0603_1608Metric"}.
    Supply nets like {"VCC":["J1.1","R1.1"]}. Assign every pin exactly once, including
    unused pins in no_connect. Existing directories are refused. Failed builds may leave files.
    """
    symbols = get_kicad_symbol_dir()
    if not symbols:
        raise FileNotFoundError("Install KiCad symbols and footprints")
    content = render(parts, nets, no_connect or [], symbols)
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    sch = folder / "design.kicad_sch"
    sch.write_text(content, encoding="utf-8")
    # Serialize the generated sheet with the installed KiCad before exporting.
    upgrade = await run_kicad_cli(["sch", "upgrade", "--force", str(sch)], timeout=120)
    if upgrade.returncode:
        raise RuntimeError(decode_output(upgrade.stderr or upgrade.stdout))
    xml = folder / "design.xml"
    report = folder / "erc.json"
    for args, dest in [
        (["export", "netlist", "--format", "kicadxml"], xml),
        (["erc", "--format", "json"], report),
    ]:
        result = await run_kicad_cli(["sch", *args, "-o", str(dest), str(sch)])
        if result.returncode:
            raise RuntimeError(decode_output(result.stderr or result.stdout))
    verify(xml, parts, nets)
    sheets = json.loads(report.read_text(encoding="utf-8"))["sheets"]
    return {
        "schematic": str(sch),
        "netlist": str(xml),
        "report": str(report),
        "verified_nets": len(nets),
        "erc_findings": sum(len(s["violations"]) for s in sheets),
    }

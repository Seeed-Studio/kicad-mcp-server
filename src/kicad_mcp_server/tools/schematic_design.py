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
from . import _audio_symbol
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


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=32, pattern=r"^[^\r\n\x00]+$")
    refs: list[str] = Field(min_length=1, max_length=3)
    note: str = Field(default="", max_length=64, pattern=r"^[^\r\n\x00]*$")


def group_by_connections(parts, nets, power_inputs=None):
    """Keep local signals together without grouping a sheet by common supply nets."""
    remain = {p.ref: p for p in parts}
    if len(remain) != len(parts) or not 1 <= len(parts) <= 18:
        raise ValueError("Use 1-18 unique references")
    rails = {"GND", "VCC", "VDD", "3V3", "5V", "VSS", "VIN", "VBUS", *(power_inputs or [])}
    members = {net: {pin.split(".")[0] for pin in pins} for net, pins in nets.items()}
    links = {ref: {n for n, refs in members.items() if ref in refs} for ref in remain}
    sections = []

    def anchor(ref):
        return ref.startswith(("U", "J", "MK"))

    while remain:
        first = min(
            remain,
            key=lambda ref: (
                not ref.startswith(("MK", "U")),
                not anchor(ref),
                -len(links[ref] - rails),
                ref,
            ),
        )
        part = remain.pop(first)
        refs = [first]
        signals = set(links[first])
        mate = None
        if part.value.endswith("-L") and first.startswith("J"):
            mate = next(
                (
                    r
                    for r in sorted(remain)
                    if r.startswith("J") and remain[r].value == part.value[:-1] + "R"
                ),
                None,
            )
            if mate:
                refs.append(mate)
                signals.update(links[mate])
                remain.pop(mate)
        while remain and len(refs) < 3:

            def score(ref, signals=signals, first=first, refs=refs):
                shared = links[ref] & signals
                weight = sum(1 / len(members[n]) for n in shared - rails)
                bypass = (
                    remain[ref].symbol == "Device:C" and len(shared & rails) >= 2 and anchor(first)
                )
                # Keep one local bypass per small device unless it needs bulk capacitance.
                if bypass and len(refs) > 1 and first.startswith("MK"):
                    bypass = False
                return (not anchor(ref), bypass, weight, len(shared))

            candidate = min(remain, key=lambda r: (*[-x for x in score(r)], r))
            _, bypass, weight, _ = score(candidate)
            must_pack = len(remain) > 3 * (5 - len(sections))
            if not must_pack and (anchor(candidate) or (not weight and not bypass)):
                break
            if not must_pack and len(refs) == 2 and part.symbol.startswith("Connector_Generic:"):
                break
            if must_pack and not (links[candidate] & signals):
                # Use spare slots in earlier matching groups before mixing unrelated nets.
                for earlier in sections:
                    known = set().union(*(links[r] for r in earlier.refs))
                    if len(earlier.refs) < 3 and links[candidate] and links[candidate] <= known:
                        earlier.refs.append(candidate)
                        remain.pop(candidate)
                        break
                if candidate not in remain:
                    continue
            refs.append(candidate)
            signals.update(links[candidate])
            remain.pop(candidate)
        if not mate and len(refs) == 2 and part.symbol.startswith("Connector_Generic:"):
            refs.reverse()
        heading = f"{first}  /  {part.value}"[:32]
        if mate:
            heading = f"{first} + {mate}  /  {part.value[:-2]}"[:32]
        if (
            not mate
            and len(refs) > 1
            and any(not (links[other] & links[first]) for other in refs if other != first)
        ):
            heading = " + ".join(refs)[:32]
        names = sorted(signals, key=lambda n: (n in rails, n))
        note = ""
        for n in names:
            text = (note + "   " + n).strip()
            if len(text) > 58:
                note += " ..."
                break
            note = text
        sections.append(Section(title=heading, refs=refs, note=note))
    return sections


def section_layout(parts, sections, pins, assigned):
    refs = [ref for section in sections for ref in section.refs]
    if not 1 <= len(sections) <= 6 or sorted(refs) != sorted(part.ref for part in parts):
        raise ValueError("Use 1-6 sections covering each reference exactly once")
    syms = {part.ref: part.symbol for part in parts}
    positions, items, direct = {}, [], {}
    for index, section in enumerate(sections):
        x, y = 16.51 + 133.35 * (index % 2), 16.51 + 48.26 * (index // 2)
        items.append(
            f'(rectangle (start {x} {y}) (end {x + 129.54} {y + 45.72}) (stroke (width 0.2) (type default) (color 105 134 154 1)) (fill (type none)) (uuid "{uuid4()}"))'
        )
        for value, offset, size in [
            (f"{index + 1:02}   {section.title}", 4.445, 1.9),
            (section.note, 41.91, 1.35),
        ]:
            if value:
                items.append(
                    f'(text {quote(value)} (at {x + 5.08} {y + offset} 0) (effects (font (size {size} {size})) (justify left)) (uuid "{uuid4()}"))'
                )
        for slot, ref in enumerate(section.refs):
            positions[ref] = (
                x + {1: 64.77, 2: 34.29 + 60.96 * slot, 3: 21.59 + 43.18 * slot}[len(section.refs)],
                y + 22.86,
            )
        if len(section.refs) != 2:
            continue
        left, right = section.refs
        # Align a capacitor supply pad with the matching header pin.
        if syms[left] != "Device:C" or not syms[right].startswith("Connector_Generic:Conn_01x"):
            continue
        rail = assigned.get(left + ".1")
        matches = [
            (num, dx, dy)
            for num, (dx, dy, a) in pins[syms[right]].items()
            if a == 0 and rail and assigned[right + "." + num] == rail
        ]
        if len(matches) == 1:
            num, dx, dy = matches[0]
            cx, cy, _ = pins["Device:C"]["1"]
            hx, hy = positions[right]
            if -8 <= dy <= 3:
                positions[left] = (positions[left][0], hy + dy - cy)
                direct[right + "." + num] = (positions[left][0] + cx, hy + dy)
    return positions, items, direct


def render(parts, nets, no_connect, symbols, sections=None, title="", power_inputs=None):
    if not 1 <= len(parts) <= (18 if sections else 12) or len({p.ref for p in parts}) != len(parts):
        raise ValueError("Use up to 12 components (18 with sections) with unique references")
    definitions, pins, pads = {}, {}, {}
    for part in parts:
        if part.symbol not in definitions:
            library, name = part.symbol.split(":")
            block = (
                _audio_symbol.symbol()
                if part.symbol == _audio_symbol.ID
                else _extract_symbol_from_kicad_sym(symbols / f"{library}.kicad_sym", name)
            )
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
    positions, items, direct = {}, [], {}
    if sections is not None:
        positions, items, direct = section_layout(parts, sections, pins, assigned)
    if power_inputs:
        if (
            len(power_inputs) > 4
            or len(set(power_inputs)) != len(power_inputs)
            or set(power_inputs) - nets.keys()
        ):
            raise ValueError("Specify up to four distinct externally driven supply nets")
        flag = _extract_symbol_from_kicad_sym(symbols / "power.kicad_sym", "PWR_FLAG")
        definitions["power:PWR_FLAG"] = _convert_symbol_to_lib_symbols_format(
            flag, "power", "PWR_FLAG"
        )
        for n, name in enumerate(power_inputs, 1):
            fx = 30.48 + 30.48 * (n - 1)
            items.append(f'''(symbol (lib_id "power:PWR_FLAG") (at {fx} 179.07 0) (unit 1)
              (in_bom no) (on_board no) (uuid "{uuid4()}")
              (property "Reference" "#FLG0{n}" (at {fx} 173.99 0) (effects (font (size 1 1)) (hide yes)))
              (property "Value" "PWR_FLAG" (at {fx} 174.625 0) (effects (font (size 1 1))))
              (pin "1" (uuid "{uuid4()}"))
              (instances (project "design" (path "/{root}" (reference "#FLG0{n}") (unit 1)))))
              (wire (pts (xy {fx} 179.07) (xy {fx} 181.61)) (uuid "{uuid4()}"))
              (label {quote(name)} (at {fx} 181.61 0) (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid "{uuid4()}"))''')
    for i, part in enumerate(parts):
        x, y = 50.8 + 60.96 * (i % 4), 43.18 + 53.34 * (i // 4)
        x, y = positions.get(part.ref, (x, y))
        # Keep annotations above horizontal signals (e.g. LED anode).
        tx, ty = x + 7.62, y
        if any(a == 180 for _, _, a in pins[part.symbol].values()):
            tx = x
            ty = y + min(0, *(dy for _, dy, _ in pins[part.symbol].values())) - 6.35
        if part.symbol == "Sensor_Audio:ICS-43434":
            tx, ty = x - 8.89, y - 9.525
        if part.symbol == _audio_symbol.ID:
            tx, ty = x, y - 14.0
        tall = bool(sections and part.symbol == "Interface_Expansion:TCA9534")
        if tall:
            tx, ty = x - 11.43, y - 13.97
        entries = []
        seen_pins = {}
        for number, (dx, dy, angle) in pins[part.symbol].items():
            if abs(dx) > 16 or abs(dy) > (16 if tall else 15):
                raise ValueError(f"{part.ref} exceeds the automatic layout cell")
            key = f"{part.ref}.{number}"
            entries.append(f'(pin {quote(number)} (uuid "{uuid4()}"))')
            if (dx, dy) in seen_pins:
                if assigned[key] != seen_pins[dx, dy]:
                    raise ValueError(f"Stacked pins on {part.ref} need the same net")
                continue
            seen_pins[dx, dy] = assigned[key]
            start = f"{x + dx:.6f} {y + dy:.6f}"
            if assigned[key] is None:
                items.append(f'(no_connect (at {start}) (uuid "{uuid4()}"))')
                continue
            if key in direct:
                ex, ey = direct[key]
                items.append(f'(wire (pts (xy {start}) (xy {ex:.6f} {ey:.6f})) (uuid "{uuid4()}"))')
                continue
            # Library pin angle points into the body. Extend in the opposite direction.
            ux, uy = {0: (-1, 0), 90: (0, 1), 180: (1, 0), 270: (0, -1)}[angle]
            if (
                sections
                and (tall or part.symbol in ("Device:C", "Device:R", "Memory_EEPROM:24LC16"))
                and angle in (90, 270)
            ):
                ux, uy, angle = -1, 0, 0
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
        (paper "A4") (title_block (title {quote(title)})) (lib_symbols {" ".join(definitions.values())})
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
    sections: list[Section] | None = None,
    title: str = "",
    power_inputs: list[str] | None = None,
    auto_sections: bool = False,
) -> dict:
    """Generate a new KiCad 10 A4 sheet, PDF, XML netlist and ERC report in a new directory.

    Use 1-12 (up to 18 with sections) small single-unit standard library parts. Example part:
    {"ref":"R1","symbol":"Device:R","value":"330","footprint":"Resistor_SMD:R_0603_1608Metric"}.
    Supply nets like {"VCC":["J1.1","R1.1"]}. Assign every pin exactly once, including
    unused pins in no_connect. Optional sections group one to three small parts each,
    e.g. [{"title":"Output","refs":["C1","J1"],"note":"3.3 V"}]. Cover every part once.
    Set auto_sections to group connected parts into up to six panels instead of supplying sections.
    power_inputs declares externally supplied nets using PWR_FLAG. Confirm actual sources.
    Existing directories are refused. Failed builds may leave files.
    """
    symbols = get_kicad_symbol_dir()
    if not symbols:
        raise FileNotFoundError("Install KiCad symbols and footprints")
    if len(title) > 48 or any(c in title for c in "\r\n\x00"):
        raise ValueError("Use a single-line title of up to 48 characters")
    if auto_sections:
        if sections is not None:
            raise ValueError("Choose manual sections or auto_sections")
        sections = group_by_connections(parts, nets, power_inputs)
    content = render(parts, nets, no_connect or [], symbols, sections, title, power_inputs)
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    if any(part.symbol == _audio_symbol.ID for part in parts):
        _audio_symbol.write_library(folder)
        (folder / "design.kicad_pro").write_text("{}", encoding="utf-8")
    sch = folder / "design.kicad_sch"
    sch.write_text(content, encoding="utf-8")
    # Serialize the generated sheet with the installed KiCad before exporting.
    upgrade = await run_kicad_cli(["sch", "upgrade", "--force", str(sch)], timeout=120)
    if upgrade.returncode:
        raise RuntimeError(decode_output(upgrade.stderr or upgrade.stdout))
    xml = folder / "design.xml"
    report = folder / "erc.json"
    pdf = sch.with_suffix(".pdf")
    for args, dest in [
        (["export", "netlist", "--format", "kicadxml"], xml),
        (["erc", "--format", "json"], report),
        (["export", "pdf"], pdf),
    ]:
        result = await run_kicad_cli(["sch", *args, "-o", str(dest), str(sch)])
        if result.returncode:
            raise RuntimeError(decode_output(result.stderr or result.stdout))
    verify(xml, parts, nets)
    sheets = json.loads(report.read_text(encoding="utf-8"))["sheets"]
    return {
        "schematic": str(sch),
        "netlist": str(xml),
        "pdf": str(pdf),
        "report": str(report),
        "verified_nets": len(nets),
        "sections": [section.model_dump() for section in sections or []],
        "erc_findings": sum(len(s["violations"]) for s in sheets),
    }

"""Compare saved circuit revisions and check the C5 debug interface on real copper."""

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_python import decode_python_output, run_kicad_python

# Seeed-Studio/OSHW-XIAO-Series 7a0866f, XIAO-STM32C5-SMD, pads 23–26.
# Original carrier coordinates, rotated into the USB-up top view below.
C5_CONTACTS = {
    23: ("SWDIO", 8.702884, -1.231564),
    24: ("SWCLK", 8.702884, 1.295376),
    25: ("NRST", 6.162884, -1.231564),
    26: ("GND", 6.162884, 1.295376),
}


def circuit(path):
    root = ET.parse(path)
    parts = {}
    for part in root.findall("components/comp"):
        ref = part.attrib["ref"]
        if ref in parts:
            raise ValueError(f"Duplicate reference {ref}")
        lib = part.find("libsource")
        parts[ref] = {
            "value": part.findtext("value"),
            "footprint": part.findtext("footprint"),
            "symbol": None if lib is None else [lib.get("lib"), lib.get("part")],
        }
    if not parts:
        raise ValueError("Empty netlist")
    pins = {}
    for net in root.findall("nets/net"):
        for node in net.findall("node"):
            key = (node.attrib["ref"], node.attrib["pin"])
            name = net.attrib["name"]
            if key in pins and pins[key] != name:
                raise ValueError(f"Multiple nets for {key}")
            pins[key] = name
    return parts, pins


def compare_exports(before, after):
    a, x = circuit(before)
    b, y = circuit(after)
    parts = [
        {"reference": r, "before": a.get(r), "after": b.get(r)}
        for r in sorted(a.keys() | b.keys())
        if a.get(r) != b.get(r)
    ]
    pins = [
        {"reference": k[0], "pin": k[1], "before": x.get(k), "after": y.get(k)}
        for k in sorted(x.keys() | y.keys())
        if x.get(k) != y.get(k)
    ]
    return {
        "same_exported_circuit": not parts and not pins,
        "same_pin_nets": not pins,
        "part_changes": parts,
        "pin_changes": pins,
        "parts": [len(a), len(b)],
        "pins": [len(x), len(y)],
    }


@mcp.tool()
async def compare_schematic_revisions(before_path: str, after_path: str) -> dict:
    """Compare two saved KiCad schematics by fresh XML exports. Ignore drawing positions and UUIDs.

    Reports changed values, symbols, footprints and pin-to-net names, including renames.
    Does not verify modes, timing, component ratings or PCB geometry.
    """
    with TemporaryDirectory() as tmp:
        outputs = []
        for i, path in enumerate([before_path, after_path]):
            source = Path(path).resolve(strict=True)
            if source.suffix != ".kicad_sch":
                raise ValueError("Expected .kicad_sch files")
            dest = Path(tmp) / f"{i}.xml"
            result = await run_kicad_cli(
                ["sch", "export", "netlist", "--format", "kicadxml", "-o", str(dest), str(source)]
            )
            if result.returncode:
                raise RuntimeError(decode_output(result.stderr or result.stdout))
            outputs.append(dest)
        return compare_exports(*outputs)


def evaluate_contacts(geometry, tolerance, net_names):
    w, h = geometry["size"]
    contacts = []
    for number, (signal, u, v) in C5_CONTACTS.items():
        x, y = 8.89 + v, 10.5 - u
        expected = net_names.get(signal, signal)
        found = []
        for pad in geometry["pads"]:
            if math.hypot(pad["x"] - x, pad["y"] - y) <= tolerance:
                found.append(pad)
        issues = []
        if len(found) != 1:
            issues.append("missing" if not found else "ambiguous")
        else:
            pad = found[0]
            if pad["net"].removeprefix("/") != expected.removeprefix("/"):
                issues.append("wrong_net")
            if not pad["back"] or not pad["exposed"]:
                issues.append("not_exposed_on_back")
            if min(pad["size"]) < 1.3 - 1e-5:
                issues.append("undersized")
        contacts.append(
            {
                "pad": number,
                "signal": signal,
                "expected_net": expected,
                "top_mm": [round(x, 6), round(y, 6)],
                "back_mm": [round(w - x, 6), round(y, 6)],
                "matches": found,
                "issues": issues,
            }
        )
    size_ok = abs(w - 17.78) <= 0.1 and abs(h - 21) <= 0.1
    return {
        "matches_c5_debug": size_ok and not any(c["issues"] for c in contacts),
        "outline_size_mm": [w, h],
        "size_ok": size_ok,
        "contacts": contacts,
        "scope": "USB up. Nominal pad centers, copper sizes and mask layer membership only. Probe access and orientation of the connector require inspection.",
    }


@mcp.tool()
async def check_xiao_swd(
    board_path: str, tolerance_mm: float = 0.05, net_names: dict[str, str] | None = None
) -> dict:
    """Check XIAO STM32C5 SWD pads 23–26 on a saved USB-up board using actual KiCad pads.

    Optionally map SWDIO, SWCLK, NRST and GND to exact board net names. This profile is
    specific to C5 geometry. Coordinates are mm from the upper left in each view.
    """
    source = Path(board_path).resolve(strict=True)
    if source.suffix != ".kicad_pcb" or not 0 <= tolerance_mm <= 0.5:
        raise ValueError("Expected .kicad_pcb and a tolerance of 0–0.5 mm")
    names = net_names or {}
    if names.keys() - {s[0] for s in C5_CONTACTS.values()} or any(
        not n.strip("/") for n in names.values()
    ):
        raise ValueError("Invalid SWD signal mapping")
    with TemporaryDirectory() as tmp:
        out = Path(tmp) / "pads.json"
        result = await run_kicad_python(
            [str(Path(__file__).with_name("_contact_geometry.py")), str(source), str(out)]
        )
        if result.returncode:
            raise RuntimeError(decode_python_output(result.stderr or result.stdout))
        return evaluate_contacts(json.loads(out.read_text(encoding="utf-8")), tolerance_mm, names)


def read_st_pins(path):
    """Read a single ST open pin data MCU file without inferring a voltage profile."""
    if path.suffix.lower() != ".xml" or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Expected an ST MCU XML file up to 16 MiB")
    text = path.read_text(encoding="utf-8-sig")
    if "<!DOCTYPE" in text:
        raise ValueError("Unsupported XML document type")
    root = ET.fromstring(text)
    if root.tag.split("}")[-1] != "Mcu":
        raise ValueError("Expected ST Mcu root")
    pins = {}
    for pin in root.findall("{*}Pin"):
        pos = pin.attrib["Position"]
        if pos in pins:
            raise ValueError(f"Duplicate physical pin {pos}")
        pins[pos] = {
            "name": pin.attrib["Name"],
            "type": pin.attrib["Type"],
            "signals": [s.attrib["Name"] for s in pin.findall("{*}Signal")],
        }
    if not pins:
        raise ValueError("No ST pins")
    return {
        "model": root.attrib["RefName"],
        "package": root.attrib["Package"],
        "version": root.get("DBVersion"),
        "pins": pins,
    }


def audit_st_pins(profile, netlist, reference, functions, connections):
    physical = profile["pins"]
    root = ET.parse(netlist)
    actual = {}
    symbols = {}
    for net in root.findall("nets/net"):
        for node in net.findall("node"):
            if node.get("ref") != reference:
                continue
            pin = node.attrib["pin"]
            if pin in actual:
                raise ValueError(f"Repeated pin {pin}")
            actual[pin] = net.attrib["name"]
            symbols[pin] = node.get("pinfunction", "")
    if not actual:
        raise ValueError(f"No netlist pins for {reference}")
    issues = []
    value = next(
        (
            comp.findtext("value")
            for comp in root.findall("components/comp")
            if comp.get("ref") == reference
        ),
        None,
    )
    model = profile["model"]
    if (
        not value
        or len(value) != len(model)
        or any(x != "x" and x != v for x, v in zip(model, value, strict=True))
    ):
        issues.append(f"Check schematic value {value} against XML model {model}")
    for pin in sorted(physical.keys() | actual.keys() | connections.keys()):
        if pin not in physical or pin not in actual:
            issues.append(f"Pin set mismatch at {pin}")
            continue
        spec = physical[pin]
        name = spec["name"].split("(")[0]
        if symbols[pin] not in (name, name + "_" + pin, spec["name"]):
            issues.append(f"{pin}: symbol {symbols[pin]} differs from {name}")
        floating = actual[pin].startswith("unconnected-")
        if spec["type"] == "Power" and floating:
            issues.append(f"{pin}: floating power pin")
        if spec["type"] == "NC" and not floating:
            issues.append(f"{pin}: NC wired to {actual[pin]}")
        if pin in connections and actual[pin] != connections[pin]:
            issues.append(f"{pin}: expected {connections[pin]}, got {actual[pin]}")
    for net, function in functions.items():
        matches = [pos for pos, n in actual.items() if n == net]
        if len(matches) != 1 or function not in physical.get(matches[0], {}).get("signals", []):
            issues.append(f"{net}: {function} unavailable or ambiguous at {matches}")
    return {
        **{k: v for k, v in profile.items() if k != "pins"},
        "reference": reference,
        "schematic_value": value,
        "physical_pins": len(physical),
        "exported_pins": len(actual),
        "issues": issues,
        "requested_functions": functions,
        "expected_pin_nets": connections,
        "power_pins": {
            pos: actual.get(pos) for pos, spec in physical.items() if spec["type"] == "Power"
        },
        "scope": "Pin identity, explicit net and alternate function checks only. Supply voltages and startup timing not verified.",
        "production_ready": False,
    }


@mcp.tool()
async def check_stm32_pin_constraints(
    schematic_path: str,
    mcu_xml: str,
    reference: str,
    expected_model: str,
    expected_package: str,
    functions: dict[str, str] | None = None,
    connections: dict[str, str] | None = None,
) -> dict:
    """Compare a saved schematic to an ST open pin data XML file for a specific package.
    functions maps exact exported net names to mux functions. connections maps ball IDs to nets.
    Use the manufacturer's XML model ID and package. Inspect each returned issue.
    """
    sch = Path(schematic_path).resolve(strict=True)
    if sch.suffix != ".kicad_sch":
        raise ValueError("Expected a saved schematic")
    profile = read_st_pins(Path(mcu_xml))
    if (profile["model"], profile["package"]) != (expected_model, expected_package):
        raise ValueError("ST XML model or package mismatch")
    with TemporaryDirectory() as tmp:
        netlist = Path(tmp) / "pins.xml"
        result = await run_kicad_cli(
            ["sch", "export", "netlist", "--format", "kicadxml", "-o", str(netlist), str(sch)]
        )
        if result.returncode:
            raise RuntimeError(decode_output(result.stderr or result.stdout))
        return audit_st_pins(profile, netlist, reference, functions or {}, connections or {})

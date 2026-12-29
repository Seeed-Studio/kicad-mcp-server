"""ESP32-S3 XIAO socket carrier with cabled peripherals."""

import json
import math
from pathlib import Path

from ..server import mcp
from ..utils.kicad_python import decode_python_output, run_kicad_python
from .circuit_blocks import (
    Bypass,
    Header,
    I2SAmplifier,
    I2SMicrophone,
    PanelKeys,
    ProtectedRail,
    Pullups,
    SettingsMemory,
    expand_blocks,
)
from .pcb_review import review_pcb_design
from .pcb_routing import route_placed_pcb
from .pcb_sync import create_pcb_from_schematic
from .schematic_design import Section, create_schematic_from_connections

PORTS = {
    "J1": ("XIAO-L", "BCLK WS - MIC_SD SDA SCL LCD_DC", 22.38, 3.4),
    "J2": ("XIAO-R", "5V GND 3V3 MOSI AMP_DIN SCK LCD_CS", 37.62, 3.4),
    "J3": ("MIC", "3V3 BCLK WS MIC_SD GND", 4, 5),
    "J4": ("AMP", "5V GND AMP_DIN WS BCLK", 56, 5),
    "J5": ("DISPLAY", "3V3 GND MOSI SCK LCD_CS LCD_DC", 56, 24),
    "J6": ("I2C", "SDA SCL 3V3 GND", 4, 26),
}


GPIO = (1, 2, 3, 4, 5, 6, 43, 44, 7, 8, 9)
SOCKET = ("J1.1", "J1.2", "J1.3", "J1.4", "J1.5", "J1.6", "J1.7", "J2.7", "J2.6", "J2.5", "J2.4")
RAILS = {"5V": "J2.1", "GND": "J2.2", "3V3": "J2.3"}


@mcp.tool()
def check_xiao_media_resources(
    nets: dict[str, list[str]],
    extra_functions: dict[str, str] | None = None,
    loads_ma: dict[str, dict[str, float]] | None = None,
    available_ma: dict[str, float] | None = None,
) -> dict:
    """Audit the ESP32S3 Media carrier socket from ports.json nets, with optional peak mA budgets.
    Map additional exclusive functions by D pin, e.g. {"D9":"MISO"}. Supply named total peak
    loads per rail and available current after upstream derating. Does not infer USB capacity.
    """
    signals = {}
    issues = []
    for name, pins in nets.items():
        for pin in pins:
            if pin in signals:
                raise ValueError(f"Repeated endpoint {pin}")
            signals[pin] = name
    mapping = {}
    for i, (pin, gpio) in enumerate(zip(SOCKET, GPIO, strict=True)):
        label = f"D{i}"
        actual = signals.get(pin)
        ref, number = pin.split(".")
        expected = PORTS[ref][1].split()[int(number) - 1]
        if (actual or "-") != expected:
            issues.append(f"{label} expected {expected}, got {actual}")
        mapping[label] = {"gpio": gpio, "pin": pin, "net": actual}
    for label, function in (extra_functions or {}).items():
        if label not in mapping:
            raise ValueError(f"Unknown pin {label}")
        if mapping[label]["net"] or label == "D2":
            issues.append(f"{function} conflicts with {label} ({mapping[label]['net'] or 'strap'})")
    for rail, pin in RAILS.items():
        if signals.get(pin) != rail:
            issues.append(f"Missing {rail} on {pin}")
    budgets = {}
    limits = available_ma or {}
    loads = loads_ma or {}
    if (limits.keys() | loads.keys()) - {"3V3", "5V"}:
        raise ValueError("Use 3V3 or 5V")
    for rail in ("3V3", "5V"):
        peaks = loads.get(rail, {})
        limit = limits.get(rail)
        if any(not math.isfinite(v) or v < 0 for v in [*peaks.values(), limits.get(rail, 0)]):
            raise ValueError("Expected finite nonnegative currents")
        if not peaks or limit is None:
            budgets[rail] = None
        else:
            margin = limit - math.fsum(peaks.values())
            budgets[rail] = margin
            if margin < 0:
                issues.append(f"{rail} overloaded by {-margin:g} mA")
    return {
        "pins": mapping,
        "issues": issues,
        "margin_ma": budgets,
        "power_inputs_complete": None not in budgets.values(),
        "production_ready": False,
    }


def media_ports(onboard_mic, onboard_amp):
    ports = PORTS.copy()
    if onboard_mic:
        del ports["J3"]
    if onboard_amp:
        ports["J4"] = ("SPK", "SPK_N SPK_P", 56, 9.2)
    return ports


def carrier(onboard_mic=False, onboard_amp=False):
    ports = media_ports(onboard_mic, onboard_amp)
    blocks = [
        Header(
            ref=ref,
            value=value,
            pins=[None if n == "-" else n for n in signals.split()],
            socket=ref in ("J1", "J2"),
        )
        for ref, (value, signals, _, _) in ports.items()
    ]
    positions = {ref: [x, y] for ref, (_, _, x, y) in ports.items()}
    for i, (rail, x, y) in enumerate(
        [("3V3", 14, 6), ("5V", 46, 6), ("3V3", 46, 24), ("3V3", 14, 34)], 1
    ):
        if i == 1 and onboard_mic:
            blocks.append(I2SMicrophone())
            positions.update(MK1=[8.05, 10.02], C1=[9, 5], R3=[14, 10])
            continue
        if i == 2 and onboard_amp:
            blocks.append(I2SAmplifier())
            positions.update(U1=[46, 10], C2=[45, 19], C5=[47, 14.4])
            continue
        ref = f"C{i}"
        blocks.append(
            Bypass(
                ref=ref,
                supply=rail,
                ground="GND",
                value="10u" if i == 2 else "100n",
                package="0805" if i == 2 else "0603",
            )
        )
        positions[ref] = [x, y]
    blocks.append(Pullups(first=1, supply="3V3", sda="SDA", scl="SCL"))
    positions.update(R1=[14, 26], R2=[14, 30])
    parts, nets, unused = expand_blocks(blocks)
    return parts, nets, positions, unused


@mcp.tool()
async def create_xiao_media_carrier(
    output_dir: str,
    optimize_capacitors: bool = False,
    onboard_mic: bool = False,
    onboard_amp: bool = False,
) -> dict:
    """Create a 60x42 mm XIAO ESP32S3 carrier for external I2S mic, amp, SPI display and I2C.

    Requires KiCad 10. Set optimize_capacitors to refine header capacitors with all headers fixed.
    Set onboard_mic for Rev B with left-channel ICS-43434 replacing J3 and fixed local C1.
    Set onboard_amp for a MAX98357A with J4 speaker outputs (1 negative, 2 positive).
    Reported distances are pad-center separations, not routed lengths.
    """
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    parts, nets, positions, unused = carrier(onboard_mic, onboard_amp)
    resources = check_xiao_media_resources(nets)
    if resources["issues"]:
        raise ValueError(resources["issues"])
    config = folder / "ports.json"
    config.write_text(
        json.dumps(
            {
                "resources": resources,
                "ports": media_ports(onboard_mic, onboard_amp),
                "onboard_mic": onboard_mic,
                "onboard_amp": onboard_amp,
                "positions": positions,
                "nets": nets,
                "capacitor_targets": {
                    **({} if onboard_mic else {"C1": "J3.1"}),
                    **({} if onboard_amp else {"C2": "J4.1"}),
                    "C3": "J5.1",
                    "C4": "J6.3",
                }
                if optimize_capacitors
                else {},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    sections = [
        Section(title=title, refs=refs, note=note)
        for title, refs, note in [
            (
                "XIAO ESP32S3   /   SOCKET",
                ["J1", "J2"],
                "USB at top. D2 unused. All signal levels are 3.3 V.",
            ),
            ("I2C   /   PULL-UPS", ["R1", "R2"], "Check parallel pull-ups on external modules."),
            (
                "I2S   /   MICROPHONE",
                ["C1", "J3"],
                "MIC_SD to D3. Set the channel on the microphone module.",
            ),
            (
                "I2S   /   AMPLIFIER",
                ["C2", "J4"],
                "External amplifier only. BCLK and WS shared with J3.",
            ),
            (
                "SPI   /   DISPLAY",
                ["C3", "J5"],
                "Write only. Display module handles reset and backlight.",
            ),
            (
                "I2C   /   EXPANSION",
                ["C4", "J6"],
                "SDA on D4 and SCL on D5. See pull-ups in section 02.",
            ),
        ]
    ]
    if onboard_mic:
        sections[2] = Section(
            title="I2S   /   ONBOARD MIC",
            refs=["C1", "MK1", "R3"],
            note="Left channel. Keep the bottom acoustic port clear.",
        )
        sections[3].note = "External amplifier only. BCLK and WS shared with MK1."
    if onboard_amp:
        sections[3] = Section(
            title="MAX98357A  /  I2S AMP",
            refs=["U1", "C2", "C5"],
            note="Left channel. Speaker across SPK_P and SPK_N only.",
        )
        sections[1].refs.append("J4")
        sections[1].title = "I2C PULL-UPS   /   SPEAKER"
        sections[1].note = "J4 is a bridge output. Do not ground either terminal."
    sch = await create_schematic_from_connections(
        str(folder / "sheet"),
        parts,
        nets,
        unused,
        sections,
        title="XIAO ESP32S3 Media Carrier" + (" Rev B" if onboard_mic or onboard_amp else ""),
        power_inputs=(["3V3"] if onboard_mic else [])
        + (["5V"] if onboard_amp else [])
        + (["GND"] if onboard_mic or onboard_amp else []),
    )
    placed = await create_pcb_from_schematic(sch["schematic"], str(folder / "placed"), 60, 42)
    result = await run_kicad_python(
        [str(Path(__file__).with_name("_media_place.py")), placed["board"], str(config)]
    )
    if result.returncode:
        raise RuntimeError(decode_python_output(result.stderr or result.stdout))
    pcb = Path(placed["board"])
    text = pcb.read_text(encoding="utf-8")
    for side in ("Top", "Bottom"):
        for layer, color in [("Solder Mask", "Black"), ("Silk Screen", "White")]:
            token = f'(type "{side} {layer}")'
            if text.count(token) != 1:
                raise ValueError("Missing board stackup layer")
            text = text.replace(token, token + f'\n(color "{color}")')
    pcb.write_text(
        text.replace('(copper_finish "None")', '(copper_finish "ENIG")'), encoding="utf-8"
    )
    widths = {"/5V": 0.5, "/3V3": 0.5}
    routed = await route_placed_pcb(placed["board"], str(folder / "carrier"), "/GND", widths)
    report = await review_pcb_design(routed["board"], "/GND", widths)
    review_path = folder / "carrier" / "review.json"
    review_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return {
        **routed,
        "schematic_pdf": sch.get("pdf"),
        "capacitor_distances": json.loads(
            pcb.with_suffix(".placement.json").read_text(encoding="utf-8")
        )["capacitor_distances"]
        if optimize_capacitors
        else {},
        "review": str(review_path),
        "advisories": len(report["advisories"]),
        "production_ready": False,
        "erc": sch["erc_findings"],
        "clean": routed["clean"] and not sch["erc_findings"] and report["native_clean"],
    }


@mcp.tool()
async def create_media_panel(output_dir: str) -> dict:
    """Create a separate 52x40 mm J6 cabled panel with OLED header, keys and settings EEPROM."""
    root = Path(output_dir)
    blocks = [
        Header(ref="J1", value="J6", pins=["SDA", "SCL", "3V3", "GND"]),
        Header(ref="J2", value="OLED", pins=["GND", "VCC", "SCL", "SDA"]),
        ProtectedRail(),
        SettingsMemory(),
        PanelKeys(),
        *[
            Bypass(ref=f"C{i}", supply="VCC", ground="GND", value="100n", package="0603")
            for i in (1, 2)
        ],
    ]
    parts, nets, nc = expand_blocks(blocks)
    sections = [
        Section(title=name, refs=refs.split(), note=note)
        for name, refs, note in [
            (
                "J6 LINK / PROTECTION",
                "J1 F1 D1",
                "3V3 from carrier. Verify fuse and TVS before assembly.",
            ),
            ("DISPLAY / OLED", "J2", "GND VCC SCL SDA. Check module pin order and pull-ups."),
            ("SETTINGS / 0x50", "U1 C1", "32 KiB EEPROM. WP low. Avoid unnecessary writes."),
            ("KEYS / 0x20", "U2 C2", "Poll P0 and P1. Configure P2 to P7 as low outputs."),
            ("KEY 1", "SW1 R1", "Active low."),
            ("KEY 2", "SW2 R2", "Active low."),
        ]
    ]
    sch = await create_schematic_from_connections(
        str(root / "sheet"),
        parts,
        nets,
        nc,
        sections,
        "XIAO Media / Control panel",
        ["3V3", "GND", "VCC"],
    )
    fixed = {
        "J1": (5, 12),
        "J2": (47, 8),
        "SW1": (17, 34),
        "SW2": (35, 34),
        "U1": (19, 11),
        "U2": (33, 16),
    }
    placed = await create_pcb_from_schematic(sch["schematic"], str(root / "placed"), 52, 40, fixed)
    pcb = Path(placed["board"])
    config = root / "panel.json"
    config.write_text(
        json.dumps(
            {
                "panel": {
                    "C1": [22.5, 6.4],
                    "C2": [38.8, 8.2],
                    "F1": [9, 25],
                    "D1": [15, 23],
                    "R1": [23, 26],
                    "R2": [30, 26],
                }
            }
        )
    )
    result = await run_kicad_python(
        [str(Path(__file__).with_name("_media_place.py")), str(pcb), str(config)]
    )
    if result.returncode:
        raise RuntimeError(decode_python_output(result.stderr or result.stdout))
    data = pcb.read_text(encoding="utf8")
    for side in ("Top", "Bottom"):
        token = f'(type "{side} Solder Mask")'
        if data.count(token) != 1:
            raise ValueError("Missing stackup")
        data = data.replace(token, token + '\n(color "Black")')
    pcb.write_text(data, encoding="utf8")
    routed = await route_placed_pcb(str(pcb), str(root / "panel"), "/GND")
    report = await review_pcb_design(routed["board"], "/GND")
    (root / "panel/review.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    return {
        **routed,
        "production_ready": False,
        "erc": sch["erc_findings"],
        "clean": routed["clean"] and not sch["erc_findings"] and report["native_clean"],
    }

"""ESP32-S3 XIAO socket carrier with cabled peripherals."""

import json
from pathlib import Path

from ..server import mcp
from ..utils.kicad_python import decode_python_output, run_kicad_python
from .pcb_review import review_pcb_design
from .pcb_routing import route_placed_pcb
from .pcb_sync import create_pcb_from_schematic
from .schematic_design import Part, Section, create_schematic_from_connections

PORTS = {
    "J1": ("XIAO-L", "BCLK WS - MIC_SD SDA SCL LCD_DC", 22.38, 3.4),
    "J2": ("XIAO-R", "5V GND 3V3 MOSI AMP_DIN SCK LCD_CS", 37.62, 3.4),
    "J3": ("MIC", "3V3 BCLK WS MIC_SD GND", 4, 5),
    "J4": ("AMP", "5V GND AMP_DIN WS BCLK", 56, 5),
    "J5": ("DISPLAY", "3V3 GND MOSI SCK LCD_CS LCD_DC", 56, 24),
    "J6": ("I2C", "SDA SCL 3V3 GND", 4, 26),
}


def carrier():
    parts = []
    nets = {}
    positions = {}

    def add(ref, value, symbol, fp, signals, x, y):
        parts.append(Part(ref=ref, value=value, symbol=symbol, footprint=fp))
        positions[ref] = [x, y]
        for i, net in enumerate(signals.split(), 1):
            if net != "-":
                nets.setdefault(net, []).append(f"{ref}.{i}")

    for ref, (value, signals, x, y) in PORTS.items():
        count = len(signals.split())
        prefix = "PinSocket" if ref in ("J1", "J2") else "PinHeader"
        add(
            ref,
            value,
            f"Connector_Generic:Conn_01x{count:02}",
            f"Connector_{prefix}_2.54mm:{prefix}_1x{count:02}_P2.54mm_Vertical",
            signals,
            x,
            y,
        )
    for i, (s, x, y) in enumerate(
        [("3V3", 14, 6), ("5V", 46, 6), ("3V3", 46, 24), ("3V3", 14, 34)], 1
    ):
        add(
            f"C{i}",
            "10u" if i == 2 else "100n",
            "Device:C",
            "Capacitor_SMD:C_0805_2012Metric" if i == 2 else "Capacitor_SMD:C_0603_1608Metric",
            s + " GND",
            x,
            y,
        )
    for i, s in enumerate(["SDA", "SCL"], 1):
        add(
            f"R{i}",
            "4.7k",
            "Device:R",
            "Resistor_SMD:R_0603_1608Metric",
            "3V3 " + s,
            14,
            22 + i * 4,
        )
    return parts, nets, positions


@mcp.tool()
async def create_xiao_media_carrier(output_dir: str, optimize_capacitors: bool = False) -> dict:
    """Create a 60x42 mm XIAO ESP32S3 carrier for external I2S mic, amp, SPI display and I2C.

    Requires KiCad 10. Set optimize_capacitors to refine C1-C4 with all headers fixed.
    Reported distances are pad-center separations, not routed lengths.
    """
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    parts, nets, positions = carrier()
    config = folder / "ports.json"
    config.write_text(
        json.dumps(
            {
                "ports": PORTS,
                "positions": positions,
                "nets": nets,
                "capacitor_targets": {"C1": "J3.1", "C2": "J4.1", "C3": "J5.1", "C4": "J6.3"}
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
    sch = await create_schematic_from_connections(
        str(folder / "sheet"), parts, nets, ["J1.3"], sections, title="XIAO ESP32S3 Media Carrier"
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

"""Reproduce the fixed N6 engineering study with KiCad 10."""

import csv
import json
from pathlib import Path

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_python import decode_python_output, run_kicad_python
from ..utils.kicad_version import get_kicad_symbol_dir
from .design_checks import audit_st_pins, check_xiao_swd, circuit, read_st_pins
from .n6.design import BALLS, FLASH, IO, POWER, design
from .n6.model import package_model
from .n6.sheet import schematic


def tables(folder, parts):
    with (folder / "pinout.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["J1", "Signal", "GPIO", "Ball", "Function"])
        for i, (signal, ball, fn) in enumerate(IO, 1):
            w.writerow([i, signal, BALLS[ball]["name"], ball, fn])
        for i, name in enumerate(["3V3", "GND", "5V"], 12):
            w.writerow([i, name, "", "", "Power"])
    with (folder / "bom.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Reference", "Value", "Footprint"])
        for ref, part in parts.items():
            if ref != "J1" and not ref.startswith("TP"):
                w.writerow([ref, part["value"], part["fp"]])


def startup_review(netlist):
    """Static invariants of this board revision, not a power simulation."""
    parts, pins = circuit(netlist)
    paths = {
        "3V3": ("U3.5", "U4.1", "U4.3", "U2.8"),
        "AON18": ("U4.5",),
        "PWR_ON": ("U5.3", "U6.5", "R11.1"),
        "USB33": ("U5.5",),
        "AUX18": ("L2.2", "R9.1"),
        "SW": ("L2.1", "U6.2"),
        "FB": ("U6.4", "R9.2", "R10.1"),
        "LX": ("L1.1",),
        "CORE": ("L1.2",),
        "BOOT0": ("R4.1", "TP4.1"),
        "BOOT1": ("U1.P13", "R5.1", "TP5.1"),
        "GND": ("R4.2", "R5.2", "R10.2", "R11.2"),
    }
    expected = {pos: "/" + POWER[v["name"]] for pos, v in BALLS.items() if v["name"] in POWER}
    checks = {"U1." + pin: net for pin, net in expected.items()}
    checks.update({endpoint: "/" + net for net, items in paths.items() for endpoint in items})
    issues = []
    for key, want in checks.items():
        got = pins.get(tuple(key.split(".")))
        if got != want:
            issues.append(f"{key}: expected {want}, got {got}")
    for ref, value in {
        "R4": "10k",
        "R5": "10k",
        "R9": "13.4k",
        "R10": "10k",
        "R11": "470k",
    }.items():
        if parts.get(ref, {}).get("value") != value:
            issues.append(f"{ref}: expected {value}")
    return {
        "checked_endpoints": len(checks),
        "issues": issues,
        "pending": [
            "Measure VDD and VDDA18AON rise, fall and reset timing per DS14791 section 3.4.7 figure 4",
            "Check PWR_ON enables, AUX18, internal SMPS feedback and VDDCORE under load",
            "Verify boot pin sampling, OTP, TAMP and XSPI single mode boot image per DS14791 section 3.6",
            "Review shared USB VBUS and 5V header without reverse isolation",
        ],
        "production_ready": False,
    }


def n6_pin_audit(xml, netlist):
    profile = read_st_pins(Path(xml))
    if (profile["model"], profile["package"]) != ("STM32N657Z0HxQ", "VFBGA142"):
        raise ValueError("Expected STM32N657Z0HxQ VFBGA142 XML")
    functions = {"/" + d: s for d, _, s in IO}
    functions.update({"/QS_" + n: "XSPIM_P2_" + n for n in FLASH.values()})
    nets = {p: "/" + POWER[v["name"]] for p, v in BALLS.items() if v["name"] in POWER}
    nets.update({"R8": "/SWCLK", "R9": "/SWDIO", "P13": "/BOOT1"})
    return audit_st_pins(profile, netlist, "U1", functions, nets)


@mcp.tool()
async def create_xiao_n6_prototype(output_dir: str, mcu_xml: str | None = None) -> dict:
    """Build a fixed six-layer STM32N657Z0 study in a NEW folder using KiCad 10.

    Optional mcu_xml checks pin compatibility against ST open pin data before routing.
    Uses a stored route for this exact layout. Double-sided assembly needs underside
    clearance. Not a production release. Check the returned findings and board before use.
    """
    symbols = get_kicad_symbol_dir()
    if not symbols:
        raise FileNotFoundError("Install KiCad 10 libraries")
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    folder_src = Path(__file__).with_name("n6")
    parts = design()
    tables(folder, parts)
    package_model(folder)
    (folder / "parts.json").write_text(json.dumps(parts, indent=2), encoding="utf-8")
    sch = schematic(folder, parts)
    pcb = sch.with_suffix(".kicad_pcb")

    async def cli(*args):
        result = await run_kicad_cli(list(map(str, args)), timeout=120)
        if result.returncode:
            raise RuntimeError(decode_output(result.stderr or result.stdout))

    await cli("sch", "upgrade", "--force", sch)
    await cli("sch", "export", "netlist", "--format", "kicadxml", "-o", folder / "net.xml", sch)
    audits = {"startup": startup_review(folder / "net.xml")}
    if mcu_xml:
        audits["pin-audit"] = n6_pin_audit(mcu_xml, folder / "net.xml")
    for name, audit in audits.items():
        (folder / f"{name}.json").write_text(json.dumps(audit, indent=2), encoding="utf8")
        if audit["issues"]:
            raise ValueError(f"Review {name}.json before routing: {audit['issues']}")
    for script, arg in [
        ("board.py", symbols.parent / "footprints"),
        ("replay.py", folder_src / "paths.txt"),
    ]:
        result = await run_kicad_python([str(folder_src / script), str(folder), str(arg)])
        if result.returncode:
            raise RuntimeError(decode_python_output(result.stderr or result.stdout))
    await cli(
        "pcb",
        "drc",
        "--refill-zones",
        "--save-board",
        "--schematic-parity",
        "--format",
        "json",
        "-o",
        folder / "drc.json",
        pcb,
    )
    await cli("sch", "erc", "--format", "json", "-o", folder / "erc.json", sch)
    swd = await check_xiao_swd(str(pcb))
    (folder / "swd.json").write_text(json.dumps(swd, indent=2), encoding="utf-8")
    d = json.loads((folder / "drc.json").read_text(encoding="utf-8"))
    e = json.loads((folder / "erc.json").read_text(encoding="utf-8"))
    return {
        "audits": audits,
        "project": str(sch.with_suffix(".kicad_pro")),
        "erc": sum(len(s["violations"]) for s in e["sheets"]),
        "drc": len(d["violations"]),
        "unconnected": len(d["unconnected_items"]),
        "parity": len(d["schematic_parity"]),
        "swd_matches_c5": swd["matches_c5_debug"],
        "production_ready": False,
    }

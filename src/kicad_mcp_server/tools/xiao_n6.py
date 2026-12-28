"""Reproduce the fixed N6 engineering study with KiCad 10."""

import csv
import json
from pathlib import Path

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_python import decode_python_output, run_kicad_python
from ..utils.kicad_version import get_kicad_symbol_dir
from .design_checks import check_xiao_swd
from .n6.design import BALLS, IO, design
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


@mcp.tool()
async def create_xiao_n6_prototype(output_dir: str) -> dict:
    """Build a fixed six-layer STM32N657Z0 study in a NEW folder using KiCad 10.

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
        "project": str(sch.with_suffix(".kicad_pro")),
        "erc": sum(len(s["violations"]) for s in e["sheets"]),
        "drc": len(d["violations"]),
        "unconnected": len(d["unconnected_items"]),
        "parity": len(d["schematic_parity"]),
        "swd_matches_c5": swd["matches_c5_debug"],
        "production_ready": False,
    }

"""Run the experimental grid router on a separate copy of a placed project."""

import json
from pathlib import Path
from shutil import copyfile

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_python import decode_python_output, run_kicad_python


@mcp.tool()
async def route_placed_pcb(board_path: str, output_dir: str, ground_net: str = "") -> dict:
    """Route a copy of an unrouted create_pcb_from_schematic project using KiCad 10.

    Give an exact net name such as /GND for two solid copper pours, or omit for no
    pours. For small rectangular two-layer boards with default rules only.
    Uses 0.25 mm tracks and clearance, 0.65/0.30 mm through vias and a 0.2 mm grid.
    Requires a new directory. Check clean and the report before using the result.
    Failed attempts may leave partial files. No edits to the original project.
    """
    source = Path(board_path).resolve(strict=True)
    if source.suffix != ".kicad_pcb":
        raise ValueError("Expected a .kicad_pcb file")
    files = [source.with_suffix(ext) for ext in (".kicad_pcb", ".kicad_sch", ".kicad_pro")]
    if not all(f.is_file() for f in files) or source.with_suffix(".kicad_dru").exists():
        raise ValueError("Expected a matching board, schematic and project without custom rules")
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    for f in files:
        copyfile(f, folder / f.name)
    board = folder / source.name
    worker = Path(__file__).with_name("_grid_router.py")
    result = await run_kicad_python([str(worker), str(board), ground_net])
    if result.returncode:
        raise RuntimeError(decode_python_output(result.stderr or result.stdout))
    report = folder / "drc.json"
    args = ["pcb", "drc", "--schematic-parity", "--format", "json", "-o", str(report)]
    if ground_net:
        args.extend(["--refill-zones", "--save-board"])
    result = await run_kicad_cli([*args, str(board)])
    if result.returncode:
        raise RuntimeError(decode_output(result.stderr or result.stdout))
    data = json.loads(report.read_text(encoding="utf-8"))
    details = json.loads(board.with_suffix(".routing.json").read_text(encoding="utf-8"))
    counts = {
        "parity": len(data["schematic_parity"]),
        "unconnected": len(data["unconnected_items"]),
        "violations": len(data["violations"]),
    }
    return {
        "board": str(board),
        "report": str(report),
        **details,
        **counts,
        "clean": not any(counts.values()),
    }

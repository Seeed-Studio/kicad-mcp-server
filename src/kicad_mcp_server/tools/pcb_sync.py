"""Create a separate, placed KiCad project from a single-sheet schematic."""

import json
import math
from pathlib import Path
from typing import Literal

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_python import decode_python_output, run_kicad_python
from ..utils.kicad_version import get_kicad_symbol_dir
from . import _audio_symbol


@mcp.tool()
async def create_pcb_from_schematic(
    schematic_path: str,
    output_dir: str,
    width_mm: float = 30,
    height_mm: float = 20,
    fixed_positions_mm: dict[str, tuple[float, float]] | None = None,
    capacitor_targets: dict[str, str] | None = None,
    ground_net: str = "",
    reserved_mm: list[tuple[float, float, float, float]] | None = None,
    preferred_edges: dict[str, Literal["left", "right", "top", "bottom"]] | None = None,
) -> dict:
    """Copy one saved KiCad 10 sheet into a NEW directory and place 1–18 standard footprints.

    Creates a fresh two-layer project with default rules. Does not copy source project
    settings, modify existing boards or route tracks. J connectors favor the left edge.
    Coordinates are footprint origins relative to the top-left board corner.
    reserved_mm rectangles [x,y,width,height] exclude footprint boxes only, not copper.
    preferred_edges biases free footprints toward the named edge without rotating them.
    Optional fixed_positions_mm anchors footprint origins, e.g. {"J1":[6,8]}.
    Use capacitor_targets like {"C1":"U1.4"} with an exact ground_net to move
    two-pad bypass capacitors closer to matching power pads. Reports center distances.
    Failed runs may leave diagnostic files in the new directory.
    """
    source = Path(schematic_path).resolve(strict=True)
    if source.suffix != ".kicad_sch" or not source.is_file():
        raise ValueError("Expected a .kicad_sch file")
    if not all(math.isfinite(size) and 5 <= size <= 300 for size in (width_mm, height_mm)):
        raise ValueError("Use board dimensions between 5 and 300 mm")
    fixed = fixed_positions_mm or {}
    targets = capacitor_targets or {}
    if any(len(pair) != 2 or not all(math.isfinite(v) for v in pair) for pair in fixed.values()):
        raise ValueError("Expected finite X,Y coordinates")
    if targets and (not ground_net.strip() or fixed.keys() & targets.keys()):
        raise ValueError("Specify ground_net and exclude fixed capacitors from targets")
    reserved = reserved_mm or []
    edges = preferred_edges or {}
    if len(reserved) > 32 or any(
        not all(math.isfinite(v) for v in rect)
        or min(rect[:2]) < 0
        or min(rect[2:]) <= 0
        or rect[0] + rect[2] > width_mm
        or rect[1] + rect[3] > height_mm
        for rect in reserved
    ):
        raise ValueError("Use up to 32 in-board placement rectangles")
    if edges.keys() & (fixed.keys() | targets.keys()):
        raise ValueError("Edge preferences require freely placed footprints")
    options = json.dumps(
        {
            "reserved": reserved,
            "edges": edges,
            "fixed": fixed,
            "targets": targets,
            "ground": ground_net,
        }
    )
    symbols = get_kicad_symbol_dir()
    if not symbols:
        raise FileNotFoundError("KiCad standard libraries not found")
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    _audio_symbol.copy_library(source, folder)
    sch = folder / source.name
    sch.write_bytes(source.read_bytes())
    xml = sch.with_suffix(".xml")
    pcb = sch.with_suffix(".kicad_pcb")
    report = folder / "drc.json"
    result = await run_kicad_cli(
        ["sch", "export", "netlist", "--format", "kicadxml", "-o", str(xml), str(sch)]
    )
    if result.returncode:
        raise RuntimeError(decode_output(result.stderr or result.stdout))
    worker = Path(__file__).with_name("_place_board.py")
    result = await run_kicad_python(
        list(
            map(
                str, [worker, xml, symbols.parent / "footprints", pcb, width_mm, height_mm, options]
            )
        )
    )
    if result.returncode:
        raise RuntimeError(decode_python_output(result.stderr or result.stdout))
    result = await run_kicad_cli(
        ["pcb", "drc", "--schematic-parity", "--format", "json", "-o", str(report), str(pcb)]
    )
    if result.returncode:
        raise RuntimeError(decode_output(result.stderr or result.stdout))
    data = json.loads(report.read_text(encoding="utf-8"))
    details = json.loads(pcb.with_suffix(".placement.json").read_text(encoding="utf-8"))
    return {
        "board": str(pcb),
        "report": str(report),
        **details,
        "routed": False,
        "parity": len(data["schematic_parity"]),
        "violations": len(data["violations"]),
        "unconnected": len(data["unconnected_items"]),
    }

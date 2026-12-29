"""Independent saved-project checks for the KiCad PCB review skill."""

import json
import math
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_python import decode_python_output, run_kicad_python
from . import _audio_symbol


@mcp.tool()
async def review_pcb_design(
    board_path: str,
    ground_net: str,
    power_widths_mm: dict[str, float] | None = None,
    footprint_gap_mm: float = 0.5,
) -> dict:
    """Review a saved single-sheet, 2/4/6-layer KiCad 10 project without writing to it.

    Supply exact net names such as /GND and optional minimum power widths like {"/VIN":0.3}.
    Checks schematic parity, native ERC/DRC, bounding-box spacing, straight track geometry
    and sampled adjacent-layer saved ground fill. Advisory checks do not establish SI/PI,
    thermal performance or manufacturability. No refill or layout edits.
    """
    source = Path(board_path).resolve(strict=True)
    widths = power_widths_mm or {}
    if source.suffix != ".kicad_pcb" or not ground_net.strip():
        raise ValueError("Specify a board and an exact ground net")
    if (
        not math.isfinite(footprint_gap_mm)
        or footprint_gap_mm < 0
        or any(not math.isfinite(w) or w <= 0 for w in widths.values())
    ):
        raise ValueError("Expected a nonnegative gap and positive finite power widths")
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        for ext in (".kicad_pcb", ".kicad_pro", ".kicad_sch", ".kicad_dru"):
            f = source.with_suffix(ext)
            if ext != ".kicad_dru" or f.exists():
                copyfile(f, folder / f.name)
        _audio_symbol.copy_library(source, folder)
        board = folder / source.name
        geometry = folder / "geometry.json"
        worker = Path(__file__).with_name("_review_board.py")
        result = await run_kicad_python(
            [
                str(worker),
                str(board),
                ground_net,
                json.dumps(widths),
                str(footprint_gap_mm),
                str(geometry),
            ]
        )
        if result.returncode:
            raise RuntimeError(decode_python_output(result.stderr or result.stdout))
        data = json.loads(geometry.read_text(encoding="utf-8"))
        native = {}
        for domain, command, target, flags in [
            ("sch", "erc", board.with_suffix(".kicad_sch"), []),
            ("pcb", "drc", board, ["--schematic-parity"]),
        ]:
            report = folder / f"{command}.json"
            result = await run_kicad_cli(
                [domain, command, *flags, "--format", "json", "-o", str(report), str(target)]
            )
            if result.returncode:
                raise RuntimeError(decode_output(result.stderr or result.stdout))
            raw = json.loads(report.read_text(encoding="utf-8"))
            if domain == "sch":
                if len(raw["sheets"]) != 1:
                    raise ValueError("Expected one schematic sheet")
                native["erc"] = raw["sheets"][0]["violations"]
            else:
                native["drc"] = raw["violations"]
                native["parity"] = raw["schematic_parity"]
                native["unconnected"] = raw["unconnected_items"]
                data["ignored_drc_checks"] = [item["key"] for item in raw.get("ignored_checks", [])]
        return {
            **data,
            "native": native,
            "counts": {key: len(items) for key, items in native.items()},
            "native_clean": not any(native.values()),
            "power_widths_mm": widths,
            "footprint_gap_mm": footprint_gap_mm,
            "scope": "Saved fill only. Adjacent ground samples do not verify continuity, current capacity or signal integrity.",
        }

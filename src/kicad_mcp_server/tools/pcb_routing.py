"""Run the experimental grid router on a separate copy of a placed project."""

import json
import math
from itertools import product
from pathlib import Path
from shutil import copyfile
from subprocess import TimeoutExpired
from typing import Literal

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli
from ..utils.kicad_python import decode_python_output, run_kicad_python
from . import _audio_symbol
from .fabrication import parallel_coverage
from .pcb_review import review_pcb_design


def _placement_options(targets, ground, reserved, mode):
    if not targets:
        if mode != "original" or reserved:
            raise ValueError("Specify capacitor_targets for placement options")
        return {}
    if not ground.strip():
        raise ValueError("Capacitor placement requires an exact ground net")
    for rect in reserved or []:
        if (
            len(rect) != 4
            or not all(math.isfinite(v) for v in rect)
            or min(rect[:2]) < 0
            or min(rect[2:]) <= 0
        ):
            raise ValueError("Expected reserved rectangles [x,y,width,height] in mm")
    return {"targets": targets, "mode": mode, "reserved": reserved or []}


@mcp.tool()
async def route_placed_pcb(
    board_path: str,
    output_dir: str,
    ground_net: str = "",
    net_widths_mm: dict[str, float] | None = None,
    priority_nets: list[str] | None = None,
    strategy: Literal["balanced", "compact", "coverage"] = "balanced",
    stitch_limit: int = 0,
    capacitor_targets: dict[str, str] | None = None,
    placement_mode: Literal["original", "translate", "rotate"] = "original",
    reserved_mm: list[tuple[float, float, float, float]] | None = None,
    copper_layers: Literal[2, 4, 6] | None = None,
    differential_pair: tuple[str, str] | None = None,
    pair_gap_mm: float = 0.25,
    tune_pair: bool = True,
    max_uncoupled_mm: float | None = None,
    bga_pins: dict[str, list[str]] | None = None,
) -> dict:
    """Route a copy of an unrouted create_pcb_from_schematic project using KiCad 10.

    bga_pins e.g. {"U1":["C3"]} adds half-pitch dogbones with 0.50/0.30 mm through
    vias for selected balls on regular circular SMD arrays. Confirm annular ring rules.
    differential_pair reserves one open horizontal or vertical F.Cu corridor before grid routing.
    Use two two-pad nets with equal widths. tune_pair adds one outward 45 degree length correction.
    Target gap applies to straight coupled sections. Optional max_uncoupled_mm rejects excess
    per-leg length outside the target gap (10 nm tolerance), including escapes and tuning.
    Give an exact net name such as /GND for two solid copper pours, or omit for no
    pours. For small rectangular 2/4/6 layer boards with default rules.
    copper_layers optionally promotes a two-layer copy. With ground, reserve In1 and
    on six layers also In4 for ground. Check the generated stackup before fabrication.
    Uses 0.25 mm tracks and clearance, 0.65/0.30 mm through vias and a 0.2 mm grid.
    Override track widths with exact net names in net_widths_mm, e.g. {"/VIN":0.5}.
    Range 0.25 to 0.65 mm. Route priority_nets in order, then wider nets, ground last.
    With ground pours, compact and coverage lower or raise the opposite obstacle penalty.
    Set stitch_limit (0-32) to add ground vias near non-ground vias on poured boards.
    Optional capacitor_targets maps movable capacitors to pins like {"C1":"U1.4"}.
    Placement mode rotate tests quarter turns and translation. reserved_mm contains
    board-relative x,y,width,height rectangles to exclude from capacitor placement.
    Requires a new directory. Check clean and the report before using the result.
    Failed attempts may leave partial files. No edits to the original project.
    """
    if not 0 <= stitch_limit <= 32 or (stitch_limit and not ground_net.strip()):
        raise ValueError("Use 0 to 32 stitching vias with an exact ground net")
    if max_uncoupled_mm is not None and (
        not differential_pair or not math.isfinite(max_uncoupled_mm) or max_uncoupled_mm < 0
    ):
        raise ValueError("Use a nonnegative uncoupled budget with a differential pair")
    pair = {}
    if differential_pair:
        if (
            len(set(differential_pair)) != 2
            or not 0.25 <= pair_gap_mm <= 2
            or ground_net in differential_pair
        ):
            raise ValueError("Expected distinct pair members and gap 0.25-2 mm")
        pair = {"nets": differential_pair, "gap": pair_gap_mm, "tune": tune_pair}
    placement = _placement_options(capacitor_targets, ground_net, reserved_mm, placement_mode)
    widths = net_widths_mm or {}
    priority = priority_nets or []
    if len(priority) != len(set(priority)) or any(
        not n.strip() or n == ground_net for n in priority
    ):
        raise ValueError("Priority nets must be unique, nonempty and exclude ground")
    if any(not name.strip() or not 0.25 <= width <= 0.65 for name, width in widths.items()):
        raise ValueError("Expected exact net names and widths from 0.25 to 0.65 mm")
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
    _audio_symbol.copy_library(source, folder)
    board = folder / source.name
    worker = Path(__file__).with_name("_grid_router.py")
    trials = []
    offsets = (0, -1, 1) if pair and tune_pair else (0,)
    for index, offset in enumerate(offsets):
        if index:
            copyfile(source, board)
        if pair:
            pair["offset"] = offset
        result = await run_kicad_python(
            [
                str(worker),
                str(board),
                ground_net,
                json.dumps(widths),
                strategy,
                json.dumps(priority),
                str(stitch_limit),
                json.dumps(placement),
                *([str(copper_layers or 0)] if copper_layers or pair or bga_pins else []),
                *([json.dumps(pair)] if pair or bga_pins else []),
                *([json.dumps(bga_pins)] if bga_pins else []),
            ]
        )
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
        if not pair:
            break
        trials.append({"offset": offset, **counts})
        if (
            not any(counts.values())
            or details["pair"]["initial_skew_mm"] <= 0.00001
            or index == len(offsets) - 1
        ):
            break
        copyfile(report, folder / f"drc-attempt-{index + 1}.json")
    budget_ok = True
    if pair:
        stats = details["pair"]
        tracks = stats["paths_mm"]
        coverage = {}
        for n, mate in (differential_pair, differential_pair[::-1]):
            coverage[n] = parallel_coverage(
                tracks[n], tracks[mate], pair_gap_mm - 0.00001, pair_gap_mm + 0.00001
            )
            if max_uncoupled_mm is not None and coverage[n]["outside_mm"] > max_uncoupled_mm:
                budget_ok = False
        stats["coverage"] = coverage
        stats["max_uncoupled_mm"] = max_uncoupled_mm
        stats["budget_ok"] = budget_ok if max_uncoupled_mm is not None else None
        details["pair"]["attempts"] = trials
        board.with_suffix(".routing.json").write_text(
            json.dumps(details, indent=2), encoding="utf8"
        )
    return {
        "board": str(board),
        "report": str(report),
        **details,
        **counts,
        "clean": not any(counts.values()) and budget_ok,
    }


def _metrics(report, length_limits=None):
    samples = report["reference_samples"]
    missing = report["missing_reference_samples"]
    warnings = report["advisories"]
    codes = {item["code"] for item in warnings}
    blockers = sorted(
        codes
        & {"below_power_width", "power_track_not_found", "arc_not_sampled", "missing_filled_ground"}
    )
    if not report["native_clean"]:
        blockers.append("native_checks")
    if not samples:
        blockers.append("no_reference_samples")
    if set(report["filled_ground_layers"]) != {
        "F.Cu",
        "B.Cu",
        *[f"In{i}.Cu" for i in range(1, report.get("copper_layers", 2) - 1)],
    }:
        blockers.append("incomplete_ground_fill")
    lengths = {name: row["length_mm"] for name, row in report["tracks_by_net"].items()}
    for name, limit in (length_limits or {}).items():
        if name not in lengths:
            blockers.append(f"missing_track:{name}")
        elif lengths[name] > limit:
            blockers.append(f"length_exceeded:{name}")
    return {
        "blockers": blockers,
        "counts": report["counts"],
        "vias": report["vias"],
        "length_mm": round(sum(lengths.values()), 4),
        "net_lengths_mm": lengths,
        "gap_fraction": missing / samples if samples else None,
        "missing_samples": missing,
        "samples": samples,
        "tight_bends": sum(a["code"] == "tight_bend" for a in warnings),
        "outside_bends": sum(a["code"] == "tight_bend" and not a["inside_pad"] for a in warnings),
        "advisories": len(warnings),
    }


@mcp.tool()
async def optimize_pcb_routing(
    board_path: str,
    output_dir: str,
    ground_net: str,
    net_widths_mm: dict[str, float] | None = None,
    priority_nets: list[str] | None = None,
    objective: Literal[
        "gap_fraction", "vias", "length_mm", "outside_bends", "pad_distance_mm"
    ] = "gap_fraction",
    stitch_limit: int = 0,
    max_net_lengths_mm: dict[str, float] | None = None,
    capacitor_targets: dict[str, str] | None = None,
    reserved_mm: list[tuple[float, float, float, float]] | None = None,
    compare_all: bool = False,
    max_outside_bends: int | None = None,
    matched_nets: list[str] | None = None,
    max_skew_mm: float | None = None,
    copper_layers: Literal[2, 4, 6] | None = None,
    differential_pair: tuple[str, str] | None = None,
    pair_gap_mm: float = 0.25,
    tune_pair: bool = True,
    max_uncoupled_mm: float | None = None,
    bga_pins: dict[str, list[str]] | None = None,
) -> dict:
    """Compare routes on copies of an unrouted, single-sheet KiCad 10 2/4/6-layer placement.

    Requires a new directory and exact ground net. Same limits as route_placed_pcb.
    Reject failed native checks, width violations and incomplete sampling. Minimize
    objective, then remaining metrics in gap fraction, via, bend and length order.
    Optional stitch_limit (0-32) applies the same ground via budget to all candidates.
    max_net_lengths_mm limits summed track length per exact net (all branches, no vias).
    Use outside_bends to minimize tight two-segment bends outside pads.
    With capacitor_targets, compare original, translated and rotated capacitor
    layouts using balanced routing. reserved_mm is a list of [x,y,width,height] boxes.
    Set compare_all with targets to evaluate all nine layout and routing combinations.
    pad_distance_mm minimizes summed supply and ground pad distances across targets.
    Set max_outside_bends to veto excessive tight bends outside pads. Specify matched_nets
    and max_skew_mm together for total planar length matching, excluding via barrels.
    Returns selected board path or null. Saved ground sampling is a heuristic only.
    """
    if not ground_net.strip():
        raise ValueError("An exact ground net is required")
    _placement_options(capacitor_targets, ground_net, reserved_mm, "original")
    if objective == "pad_distance_mm" and not capacitor_targets:
        raise ValueError("pad_distance_mm requires capacitor_targets")
    if max_outside_bends is not None and max_outside_bends < 0:
        raise ValueError("Negative bend budget")
    if matched_nets is not None or max_skew_mm is not None:
        if (
            not matched_nets
            or len(set(matched_nets)) < 2
            or any(not n.strip() for n in matched_nets)
            or len(set(matched_nets)) != len(matched_nets)
            or max_skew_mm is None
            or not math.isfinite(max_skew_mm)
            or max_skew_mm < 0
        ):
            raise ValueError(
                "Specify at least two unique matched nets and a nonnegative skew budget"
            )
    limits = max_net_lengths_mm or {}
    if any(not n.strip() or not math.isfinite(v) or v <= 0 for n, v in limits.items()):
        raise ValueError("Use exact net names and positive finite length limits")
    order = list(dict.fromkeys([objective, "gap_fraction", "vias", "outside_bends", "length_mm"]))
    folder = Path(output_dir).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    candidates = []
    modes = ("original", "translate", "rotate") if capacitor_targets else ("original",)
    strategies = (
        ("balanced", "compact", "coverage")
        if compare_all or not capacitor_targets
        else ("balanced",)
    )
    for mode, strategy in product(modes, strategies):
        variant = strategy
        if capacitor_targets:
            variant = f"{mode}-{strategy}" if compare_all else mode
        target = folder / variant
        options = (
            {
                "capacitor_targets": capacitor_targets,
                "placement_mode": mode,
                "reserved_mm": reserved_mm,
            }
            if capacitor_targets
            else {}
        )
        if differential_pair or max_uncoupled_mm is not None:
            options.update(
                max_uncoupled_mm=max_uncoupled_mm,
                differential_pair=differential_pair,
                pair_gap_mm=pair_gap_mm,
                tune_pair=tune_pair,
            )
        if bga_pins:
            options["bga_pins"] = bga_pins
        if copper_layers:
            options["copper_layers"] = copper_layers
        label = {"variant": variant, "strategy": strategy, "placement_mode": mode}
        try:
            routed = await route_placed_pcb(
                board_path,
                str(target),
                ground_net,
                net_widths_mm,
                priority_nets,
                strategy,
                stitch_limit,
                **options,
            )
            review = await review_pcb_design(routed["board"], ground_net, net_widths_mm)
        except (RuntimeError, TimeoutError, TimeoutExpired) as exc:
            candidates.append(
                {
                    **label,
                    "blockers": ["execution_failed"],
                    "error": (str(exc).strip() or type(exc).__name__).splitlines()[-1],
                }
            )
            continue
        path = target / "review.json"
        path.write_text(json.dumps(review, indent=2), encoding="utf-8")
        metrics = _metrics(review, limits)
        if max_outside_bends is not None and metrics["outside_bends"] > max_outside_bends:
            metrics["blockers"].append("outside_bends_exceeded")
        if matched_nets:
            lengths = metrics["net_lengths_mm"]
            missing = set(matched_nets) - lengths.keys()
            if missing:
                metrics["blockers"].extend(f"missing_match:{name}" for name in sorted(missing))
            else:
                values = [lengths[name] for name in matched_nets]
                metrics["skew_mm"] = round(max(values) - min(values), 4)
                if metrics["skew_mm"] > max_skew_mm:
                    metrics["blockers"].append("skew_exceeded")
        if capacitor_targets:
            distances = routed["capacitor_distances"]
            metrics["capacitor_distances"] = distances
            metrics["pad_distance_mm"] = round(
                sum(row["after_mm"] + row["ground_after_mm"] for row in distances.values()), 4
            )
        if routed.get("pair"):
            metrics["pair"] = routed["pair"]
            if routed["pair"]["budget_ok"] is False:
                metrics["blockers"].append("uncoupled_exceeded")
        if not routed["clean"] and (
            "uncoupled_exceeded" not in metrics["blockers"] or not review["native_clean"]
        ):
            metrics["blockers"].append("routing_drc")
        candidates.append(
            {
                **label,
                "board": routed["board"],
                "review": str(path),
                "repairs": routed.get("repairs", []),
                "stitches": routed.get("stitches", []),
                **metrics,
            }
        )
    best = min(
        (c for c in candidates if not c["blockers"]),
        key=lambda c: tuple(c[k] for k in order),
        default=None,
    )
    summary = folder / "comparison.json"
    result = {
        "order": order,
        "max_net_lengths_mm": limits,
        "max_outside_bends": max_outside_bends,
        "matched_nets": matched_nets,
        "max_skew_mm": max_skew_mm,
        "stitch_limit": stitch_limit,
        "ground_net": ground_net,
        "priority_nets": priority_nets or [],
        "net_widths_mm": net_widths_mm or {},
        "candidates": candidates,
        "capacitor_targets": capacitor_targets or {},
        "reserved_mm": reserved_mm or [],
        "selected": best["variant"] if best else None,
        "board": best["board"] if best else None,
        "report": str(summary),
        "production_ready": False,
    }
    summary.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result

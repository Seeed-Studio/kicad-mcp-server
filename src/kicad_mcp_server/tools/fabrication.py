"""Verified exports from flat, saved KiCad projects."""

import hashlib
import json
import math
import re
import shutil
import tempfile
from pathlib import Path

import sexpdata

from ..server import mcp
from ..utils.kicad_cli import decode_output, run_kicad_cli


def copy_library(source, root):
    for name, suffix in (("sym-lib-table", ".kicad_sym"), ("fp-lib-table", ".pretty")):
        table = source.parent / name
        if not table.exists():
            continue
        for row in sexpdata.loads(table.read_text(encoding="utf8"))[1:]:
            if str(row[0]) != "lib":
                continue
            uri = next(entry[1] for entry in row[1:] if str(entry[0]) == "uri")
            local = uri.removeprefix("${KIPRJMOD}/")
            if local == uri or not local.endswith(suffix) or not re.fullmatch(r"[\w.-]+", local):
                raise ValueError(f"Unsupported library URI in {name}")
            path = source.parent / local
            if suffix == ".pretty":
                (root / local).mkdir(exist_ok=True)
                for mod in path.glob("*.kicad_mod"):
                    shutil.copyfile(mod, root / local / mod.name)
            else:
                shutil.copyfile(path, root / local)
        shutil.copyfile(table, root / name)


def plot_layers(board):
    tree = sexpdata.loads(board.read_text(encoding="utf8"))
    layers = next(row for row in tree[1:] if str(row[0]) == "layers")
    copper = [row[1] for row in layers[1:] if re.fullmatch(r"(F|B|In[0-9]+)\.Cu", row[1])]
    if not {"F.Cu", "B.Cu"} <= set(copper):
        raise ValueError("Missing outer copper layers")
    setup = next(row for row in tree[1:] if str(row[0]) == "setup")
    for block in setup[1:]:
        if str(block[0]) == "stackup":
            declared = [
                entry[1]
                for entry in block[1:]
                if str(entry[0]) == "layer" and entry[1].endswith(".Cu")
            ]
            if declared != copper:
                raise ValueError("Physical stackup does not match enabled copper layers")
    return copper + ["F.Mask", "B.Mask", "F.SilkS", "B.SilkS", "F.Paste", "B.Paste", "Edge.Cuts"]


async def checked(*args):
    result = await run_kicad_cli(list(args), timeout=180)
    if result.returncode:
        raise RuntimeError(decode_output(result.stderr or result.stdout))


def check_reports(erc, drc):
    if not erc["sheets"] or any(sheet["violations"] for sheet in erc["sheets"]):
        raise ValueError("ERC findings or missing sheets")
    for key in ("violations", "unconnected_items", "schematic_parity"):
        if drc[key]:
            raise ValueError(f"DRC {key}: {len(drc[key])} findings")


@mcp.tool()
async def export_fabrication_bundle(board_path: str, output_dir: str) -> dict:
    """Check a saved single-sheet KiCad 10 project and export review files to a new directory.
    Requires same-stem project and schematic. Never places orders or modifies source files.
    """
    source = Path(board_path).resolve(strict=True)
    dest = Path(output_dir).absolute()
    if source.suffix != ".kicad_pcb" or dest.exists():
        raise ValueError("Expected .kicad_pcb and unused output directory")
    routing = source.with_suffix(".routing.json")
    if routing.is_file():
        pair = json.loads(routing.read_text(encoding="utf8")).get("pair")
        if pair and pair.get("budget_ok") is False:
            raise ValueError("Pair exceeds the requested uncoupled length budget")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        root = Path(temp)
        board = root / source.name
        sch = board.with_suffix(".kicad_sch")
        for ext in (".kicad_pcb", ".kicad_pro", ".kicad_sch", ".kicad_dru"):
            path = source.with_suffix(ext)
            if ext != ".kicad_dru" or path.exists():
                shutil.copyfile(path, root / path.name)
        if any(
            str(row[0]) == "sheet" for row in sexpdata.loads(sch.read_text(encoding="utf8"))[1:]
        ):
            raise ValueError("Hierarchical schematics are unsupported")
        copy_library(source, root)
        layers = plot_layers(board)
        out = root / "release"
        fab = out / "fabrication"
        fab.mkdir(parents=True)
        erc = out / "erc.json"
        drc = out / "drc.json"
        await checked("sch", "erc", "--format", "json", "-o", str(erc), str(sch))
        await checked(
            "pcb",
            "drc",
            "--refill-zones",
            "--save-board",
            "--schematic-parity",
            "--format",
            "json",
            "-o",
            str(drc),
            str(board),
        )
        check_reports(*(json.loads(p.read_text(encoding="utf8")) for p in (erc, drc)))
        await checked(
            "pcb",
            "export",
            "gerbers",
            "--layers",
            ",".join(layers),
            "--no-protel-ext",
            "-o",
            str(fab),
            str(board),
        )
        await checked(
            "pcb", "export", "drill", "--excellon-separate-th", "-o", str(fab), str(board)
        )
        await checked("sch", "export", "bom", "--exclude-dnp", "-o", str(out / "bom.csv"), str(sch))
        await checked(
            "pcb",
            "export",
            "pos",
            "--format",
            "csv",
            "--units",
            "mm",
            "--side",
            "both",
            "--exclude-dnp",
            "-o",
            str(out / "positions.csv"),
            str(board),
        )
        if len(list(fab.glob("*.gbr"))) != len(layers) or not list(fab.glob("*.drl")):
            raise ValueError("Incomplete Gerber or drill set")
        for name in ("bom.csv", "positions.csv"):
            if len((out / name).read_text(encoding="utf8").splitlines()) < 2:
                raise ValueError(f"No rows in {name}")
        hashes = {}
        for path in out.rglob("*"):
            if path.is_file():
                if not path.stat().st_size:
                    raise ValueError(f"Empty {path.name}")
                hashes[path.relative_to(out).as_posix()] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
        manifest = {"layers": layers, "production_ready": False, "sha256": hashes}
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
        out.rename(dest)
        return {"directory": str(dest), **manifest}


def parallel_coverage(tracks, mates, minimum, maximum):
    """Union projections of in-range parallel copper, ignoring pads and vias."""
    total = covered = 0.0
    for a, b, width, layer in tracks:
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if not length:
            continue
        total += length
        x, y = dx / length, dy / length
        spans = []
        for c, d, w, side in mates:
            if side != layer:
                continue
            u, v = d[0] - c[0], d[1] - c[1]
            if abs(u * y - v * x) > 1e-5 * math.hypot(u, v):
                continue
            gap = abs((c[0] - a[0]) * y - (c[1] - a[1]) * x) - (width + w) / 2
            if minimum - 1e-7 <= gap <= maximum + 1e-7:
                lo, hi = sorted((p[0] - a[0]) * x + (p[1] - a[1]) * y for p in (c, d))
                spans.append((max(lo, 0), min(hi, length)))
        end = 0
        for lo, hi in sorted(spans):
            covered += max(0, hi - max(lo, end))
            end = max(end, hi)
    return {
        "total_mm": round(total, 6),
        "parallel_mm": round(covered, 6),
        "outside_mm": round(total - covered, 6),
    }


@mcp.tool()
async def check_routing_constraints(
    board_path: str,
    output_dir: str,
    nets: list[str],
    source_note: str,
    max_skew_mm: float,
    min_gap_mm: float | None = None,
    max_gap_mm: float | None = None,
    max_uncoupled_mm: float | None = None,
    min_width_mm: float | None = None,
    max_length_mm: float | None = None,
) -> dict:
    """Apply sourced length/skew/width and optional P/N gap rules to a new KiCad 10 project copy.
    Use exact routed net names. Never infers electrical limits or overwrites existing rules.
    """
    source = Path(board_path).resolve(strict=True)
    dest = Path(output_dir).absolute()
    if source.suffix != ".kicad_pcb" or dest.exists() or source.with_suffix(".kicad_dru").exists():
        raise ValueError("Expected board without custom rules and unused output directory")
    if (
        not source_note.strip()
        or len(set(nets)) != len(nets)
        or not 2 <= len(nets) <= 32
        or any(not re.fullmatch(r"[/A-Za-z0-9_.+-]+", n) for n in nets)
    ):
        raise ValueError("Supply a constraint source and 2-32 unique exact net names")

    def mm(x):
        if not 0.000001 <= x <= 10000:
            raise ValueError("Invalid dimension in mm")
        return f"{x:.6f}mm"

    terms = [f"(constraint skew (max {mm(max_skew_mm)}))"]
    if min_width_mm is not None:
        terms.append(f"(constraint track_width (min {mm(min_width_mm)}))")
    if max_length_mm is not None:
        terms.append(f"(constraint length (max {mm(max_length_mm)}))")
    if any(x is not None for x in (min_gap_mm, max_gap_mm, max_uncoupled_mm)):
        if (
            len(nets) != 2
            or nets[0][:-1] != nets[1][:-1]
            or {nets[0][-1], nets[1][-1]} not in ({"P", "N"}, {"P", "M"}, {"+", "-"})
        ):
            raise ValueError("Use one P/N, P/M or +/- pair")
        if min_gap_mm is None or max_gap_mm is None or min_gap_mm > max_gap_mm:
            raise ValueError("Specify ordered minimum and maximum pair gaps")
        terms.append(f"(constraint diff_pair_gap (min {mm(min_gap_mm)}) (max {mm(max_gap_mm)}))")
        if max_uncoupled_mm is not None:
            terms.append(f"(constraint diff_pair_uncoupled (max {mm(max_uncoupled_mm)}))")
    condition = " || ".join(f"A.NetName == '{name}'" for name in nets)
    rules = (
        '(version 1)\n(rule "Route group"\n  (condition "'
        + condition
        + '")\n  '
        + "\n  ".join(terms)
        + ")\n"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        folder = Path(temp) / "project"
        folder.mkdir()
        board = folder / source.name
        for ext in (".kicad_sch", ".kicad_pcb", ".kicad_pro"):
            shutil.copyfile(source.with_suffix(ext), board.with_suffix(ext))
        copy_library(source, folder)
        layers = plot_layers(board)
        tracks = {n: [] for n in nets}
        used = {n: set() for n in nets}
        for row in sexpdata.loads(board.read_text(encoding="utf8"))[1:]:
            if str(row[0]) in ("segment", "arc"):
                fields = {str(r[0]): r[1] for r in row[1:] if isinstance(r, list) and len(r) > 1}
                if fields.get("net") in used:
                    used[fields["net"]].add(fields["layer"])
                    if min_gap_mm is not None:
                        if str(row[0]) == "arc":
                            raise ValueError("Pair projection requires straight segments")
                        coords = {str(r[0]): r[1:3] for r in row[1:] if isinstance(r, list)}
                        tracks[fields["net"]].append(
                            (coords["start"], coords["end"], fields["width"], fields["layer"])
                        )
        if not all(used.values()):
            raise ValueError("Missing routed copper on one or more selected nets")
        board.with_suffix(".kicad_dru").write_text(rules, encoding="utf8")
        report = folder / "drc.json"
        await checked(
            "pcb",
            "drc",
            "--refill-zones",
            "--schematic-parity",
            "--format",
            "json",
            "-o",
            str(report),
            str(board),
        )
        drc = json.loads(report.read_text(encoding="utf8"))
        counts = {k: len(drc[k]) for k in ("violations", "unconnected_items", "schematic_parity")}
        coverage = {}
        if min_gap_mm is not None:
            for n, mate in (nets, nets[::-1]):
                coverage[n] = parallel_coverage(tracks[n], tracks[mate], min_gap_mm, max_gap_mm)
                if max_uncoupled_mm is not None:
                    coverage[n]["over_budget"] = coverage[n]["outside_mm"] > max_uncoupled_mm
        result = {
            "parallel_coverage": coverage,
            "source_note": source_note,
            "rules": rules,
            "copper": [n for n in layers if n.endswith(".Cu")],
            "used": {n: sorted(v) for n, v in used.items()},
            "counts": counts,
            "production_ready": False,
        }
        (folder / "constraints.json").write_text(json.dumps(result, indent=2), encoding="utf8")
        folder.rename(dest)
        return {"board": str(dest / source.name), **result}

"""Verified exports from flat, saved KiCad projects."""

import hashlib
import json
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

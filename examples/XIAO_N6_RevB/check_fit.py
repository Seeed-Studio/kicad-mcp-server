"""Rotate official XIAO carrier footprints into the USB-up module view."""

import csv
import sys
from pathlib import Path

import sexpdata


def pads(path, maximum=14):
    for pad in sexpdata.loads(path.read_text(encoding="utf-8")):
        if not isinstance(pad, list) or str(pad[0]) != "pad" or int(pad[1]) > maximum:
            continue
        at = next(s for s in pad[4:] if str(s[0]) == "at")
        yield int(pad[1]), str(pad[2]), at[1], at[2]


def compare(libs, here):
    dip = {
        i: (y, -x) for i, t, x, y in pads(libs / "XIAO-SAMD21-DIP.kicad_mod") if t == "thru_hole"
    }
    smd = {i: (y, -x) for i, t, x, y in pads(libs / "XIAO-STM32C5-SMD.kicad_mod")}
    own = list(pads(here / "N6.pretty/XIAO14.kicad_mod"))
    assert len(dip) == len(smd) == 14 and len(own) == 28
    with (here / "fit.csv").open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(
            [
                "Pin",
                "DIP_x",
                "DIP_y",
                "N6_hole_x",
                "N6_hole_y",
                "STM32C5_land_x",
                "STM32C5_land_y",
                "N6_half_x",
                "N6_half_y",
                "center_inside_land",
            ]
        )
        for i in range(1, 15):
            hole, edge = sorted(
                [(x, y) for n, _, x, y in own if n == i], key=lambda pos: abs(pos[0])
            )
            inside = abs(edge[0] - smd[i][0]) < 1.375 and abs(edge[1] - smd[i][1]) < 1
            if hole != dip[i] or not inside:
                raise ValueError(f"Pin {i} is out of alignment")
            out.writerow([i, *dip[i], *hole, *smd[i], *edge, inside])


if __name__ == "__main__":
    compare(Path(sys.argv[1]), Path(__file__).parent)


def verify_debug(libs, here):
    import json

    official = {
        i: (8.89 + y, 10.5 - x) for i, t, x, y in pads(libs / "XIAO-STM32C5-SMD.kicad_mod", 26)
    }
    layout = json.loads((here / "placement.json").read_text())
    with (here / "debug.csv").open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["C5", "N6", "Signal", "Top X", "Top Y", "Back X", "Back Y"])
        for i, ref, net in [
            (23, "TP1", "SWDIO"),
            (24, "TP2", "SWCLK"),
            (25, "TP3", "NRST"),
            (26, "TP7", "GND"),
        ]:
            x, y, _, back = layout[ref]
            if not back or max(abs(x - official[i][0]), abs(y - official[i][1])) > 0.00001:
                raise ValueError(ref)
            out.writerow([i, ref, net, x, y, round(17.78 - x, 6), y])


if __name__ == "__main__":
    verify_debug(Path(sys.argv[1]), Path(__file__).parent)

"""KiCad 10 worker for the N6 project. Coordinates are relative to board top left."""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pcbnew as p


def point(x, y):
    return p.VECTOR2I_MM(100 + x, 80 + y)


def build(folder, libs):
    target = str(folder / "XIAO_N6.kicad_pcb")
    board = p.NewBoard(target)
    board.SetCopperLayerCount(6)
    board.GetDesignSettings().SetBoardThickness(p.FromMM(1.2))
    design = ET.parse(folder / "net.xml")
    parts = json.loads((folder / "parts.json").read_text(encoding="utf-8"))
    stamps = {n.get("ref"): n.findtext("tstamps") for n in design.findall("components/comp")}
    networks = {}
    for entry in design.findall("nets/net"):
        name = entry.get("name")
        net = p.NETINFO_ITEM(board, name)
        board.Add(net)
        for node in entry.findall("node"):
            networks[node.get("ref"), node.get("pin")] = net
    # Seeed XIAO library envelope, with the 21 mm length rounded from 20.955.
    r = 1.905
    d = r * (1 - 2**-0.5)
    w, h = 17.78, 21
    for a, b, mid, end in [
        ((r, 0), (w - r, 0), (w - d, d), (w, r)),
        ((w, r), (w, h - r), (w - d, h - d), (w - r, h)),
        ((w - r, h), (r, h), (d, h - d), (0, h - r)),
        ((0, h - r), (0, r), (d, d), (r, 0)),
    ]:
        for arc in (False, True):
            line = p.PCB_SHAPE(board)
            line.SetLayer(p.Edge_Cuts)
            line.SetWidth(p.FromMM(0.05))
            if arc:
                line.SetShape(p.SHAPE_T_ARC)
                line.SetArcGeometry(point(*b), point(*mid), point(*end))
            else:
                line.SetShape(p.SHAPE_T_SEGMENT)
                line.SetStart(point(*a))
                line.SetEnd(point(*b))
            board.Add(line)

    def label(text, x, y, size):
        silk = p.PCB_TEXT(board)
        silk.SetText(text)
        silk.SetLayer(p.F_SilkS)
        silk.SetTextSize(p.VECTOR2I_MM(size, size))
        silk.SetTextThickness(p.FromMM(0.105))
        silk.SetPosition(point(x, y))
        board.Add(silk)

    for x, names in [
        (1.13, ["0", "1", "2", "3", "4", "5", "6"]),
        (16.65, ["5V", "G", "3V", "10", "9", "8", "7"]),
    ]:
        for i, name in enumerate(names):
            label(name, x, 1.61 + 2.54 * i, 0.57)
    label("N6", 16.4, 19.5, 0.6)
    label("A", 1.27, 19.5, 0.6)
    fps = {}
    for ref, part in parts.items():
        lib, name = part["fp"].split(":")
        fp = p.FootprintLoad(str((folder if lib == "N6" else libs) / (lib + ".pretty")), name)
        if not fp:
            raise ValueError(part["fp"])
        fp.SetFPIDAsString(part["fp"])
        fp.SetReference(ref)
        fp.SetValue(part["value"])
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)
        path = p.KIID_PATH()
        path.append(p.KIID(stamps[ref]))
        fp.SetPath(path)
        fp.SetSheetfile("XIAO_N6.kicad_sch")
        fp.SetPosition(point(0, 0))
        board.Add(fp)
        fps[ref] = fp
        used = set()
        for pad in fp.Pads():
            n = pad.GetNumber()
            if n:
                pad.SetNet(networks[ref, n])
                used.add(n)
        if used != set(part["pins"]):
            raise ValueError((ref, used, set(part["pins"])))
    occupied = [[], []]
    placed = {}

    def reserve(ref, x, y, angle, back):
        fp = fps[ref]
        if back:
            fp.Flip(fp.GetPosition(), p.FLIP_DIRECTION_LEFT_RIGHT)
        fp.SetOrientationDegrees(angle)
        fp.SetPosition(point(x, y))
        placed[ref] = [x, y, angle, back]
        if ref == "J1":
            for pad in fp.Pads():
                u, v = p.ToMM(pad.GetPosition())
                for boxes in occupied:
                    boxes.append((u - 101, v - 81, u - 99, v - 79))
            return
        box = fp.GetBoundingBox(False, False)
        occupied[back].append(
            (
                p.ToMM(box.GetLeft()) - 100,
                p.ToMM(box.GetTop()) - 80,
                p.ToMM(box.GetRight()) - 100,
                p.ToMM(box.GetBottom()) - 80,
            )
        )
        for pad in fp.Pads():
            if pad.GetDrillSize().x:
                b = pad.GetBoundingBox()
                occupied[1 - back].append(
                    (
                        p.ToMM(b.GetLeft()) - 100.25,
                        p.ToMM(b.GetTop()) - 80.25,
                        p.ToMM(b.GetRight()) - 99.75,
                        p.ToMM(b.GetBottom()) - 79.75,
                    )
                )

    for ref, part in parts.items():
        if part["xy"]:
            reserve(ref, *part["xy"], part["angle"], part["back"])

    def anchor(ref):
        if ref.startswith("R"):
            return [
                (5, 6),
                (12, 6),
                (7, 8),
                (6, 10),
                (10, 16),
                (12, 11),
                (12, 11),
                (12, 11),
                (5, 11),
                (5, 11),
                (5, 10),
                (4, 12),
            ][int(ref[1:]) - 1]
        i = int(ref[1:])
        if i <= 5:
            return [(5, 11), (4, 15), (4, 18), (13, 18), (9, 18)][i - 1]
        if i <= 13:
            return [(4, 18), (12, 11), (11, 10), (11, 11), (11, 12), (11, 13), (11, 14), (10, 9)][
                i - 6
            ]
        if i <= 17:
            return (8, 16)
        if i <= 28:
            return (5, 13)
        if i <= 37:
            return (7, 14)
        return {"HSE_IN": (7, 6), "HSE_OUT": (10, 6), "BST": (5, 12)}.get(
            parts[ref]["pins"]["1"][1], (5, 11)
        )

    def size(ref):
        b = fps[ref].GetBoundingBox(False, False)
        return p.ToMM(b.GetWidth()), p.ToMM(b.GetHeight())

    priority = [
        "C43",
        "R12",
        "C40",
        "R9",
        "R10",
        "C41",
        "C42",
        "C1",
        "C18",
        "C19",
        "C29",
        "C30",
        "C31",
        "C32",
        "C7",
        "C8",
        "C9",
        "C10",
        "R3",
    ]
    targets = {
        "C43": (5.4, 14.2, 1),
        "R12": (3.3, 13.7, 0),
        "C40": (3.3, 14.5, 0),
        "R9": (6.2, 9.8, 1),
        "R10": (6.3, 9.0, 1),
        "C41": (7, 6, 1),
        "C42": (10.7, 7, 1),
        "C1": (3.8, 10, 1),
        "C7": (13, 9, 1),
    }
    for ref in sorted(
        (r for r in parts if r not in placed),
        key=lambda r: priority.index(r) if r in priority else 100 - sum(size(r)),
    ):
        ax, ay = anchor(ref)
        if ref in targets:
            ax, ay, _ = targets[ref]
        best = None
        for side in (0, 1):
            for angle in (0, 90):
                w, h = size(ref)
                if angle:
                    w, h = h, w
                for ix in range(12, 78):
                    x = ix / 5
                    if x - w / 2 < 2.24 or x + w / 2 > 15.54:
                        continue
                    for iy in range(3, 103):
                        y = iy / 5
                        score = (x - ax) ** 2 + (y - ay) ** 2
                        if ref in targets and targets[ref][2] != side:
                            score += 30
                        if (best and score >= best[0]) or y - h / 2 < 0.35 or y + h / 2 > 20.65:
                            continue
                        if all(
                            x + w / 2 + 0.04 < a
                            or x - w / 2 - 0.04 > c
                            or y + h / 2 + 0.04 < b
                            or y - h / 2 - 0.04 > d
                            for a, b, c, d in occupied[side]
                        ):
                            best = score, x, y, angle, side
        if not best:
            raise ValueError(f"No space for {ref}")
        reserve(ref, *best[1:])
    (folder / "placement.json").write_text(json.dumps(placed, indent=2))
    if not p.SaveBoard(target, board):
        raise OSError(target)
    pro = folder / "XIAO_N6.kicad_pro"
    settings = json.loads(pro.read_text(encoding="utf-8"))
    settings["board"]["design_settings"]["rules"].update(
        min_text_height=0.55,
        min_text_thickness=0.1,
        min_clearance=0.09,
        min_track_width=0.09,
        min_copper_edge_clearance=0.25,
        min_hole_clearance=0.15,
    )
    settings["net_settings"]["classes"][0].update(clearance=0.1, track_width=0.1)
    pro.write_text(json.dumps(settings, indent=2), encoding="utf-8")


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))

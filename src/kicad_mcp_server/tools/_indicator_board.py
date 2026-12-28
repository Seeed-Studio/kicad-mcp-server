"""Standalone KiCad Python worker for the fixed indicator layout."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pcbnew as p

PLACEMENT = {"J1": (104, 87, 0), "R1": (112, 87, 0), "D1": (120, 87, 180)}
CONNECTIONS = {
    "/3V3": {("J1", "1"), ("R1", "1")},
    "/LED_A": {("R1", "2"), ("D1", "2")},
    "/GND": {("D1", "1"), ("J1", "2")},
}


def build(xml, libraries, target):
    design = ET.parse(xml)
    board = p.NewBoard(target)
    corners = [(100, 80), (125, 80), (125, 96), (100, 96)]
    for start, end in zip(corners, corners[1:] + corners[:1], strict=True):
        edge = p.PCB_SHAPE(board)
        edge.SetShape(p.SHAPE_T_SEGMENT)
        edge.SetLayer(p.Edge_Cuts)
        edge.SetWidth(p.FromMM(0.05))
        edge.SetStart(p.VECTOR2I_MM(*start))
        edge.SetEnd(p.VECTOR2I_MM(*end))
        board.Add(edge)

    for label, y in [("3V3", 87), ("GND", 89.54)]:
        text = p.PCB_TEXT(board)
        text.SetText(label)
        text.SetLayer(p.F_SilkS)
        text.SetTextSize(p.VECTOR2I_MM(0.85, 0.85))
        text.SetTextThickness(p.FromMM(0.15))
        text.SetPosition(p.VECTOR2I_MM(108, y))
        board.Add(text)

    pads = {}
    for part in design.findall("components/comp"):
        ref = part.attrib["ref"]
        x, y, angle = PLACEMENT[ref]
        identifier = part.findtext("footprint")
        library, name = identifier.split(":")
        fp = p.FootprintLoad(str(Path(libraries) / f"{library}.pretty"), name)
        if not fp:
            raise ValueError(f"Missing footprint {identifier}")
        fp.SetFPIDAsString(identifier)
        fp.SetReference(ref)
        fp.SetValue(part.findtext("value"))
        path = p.KIID_PATH()
        path.append(p.KIID(part.findtext("tstamps")))
        fp.SetPath(path)
        fp.SetSheetfile("indicator.kicad_sch")
        fp.SetPosition(p.VECTOR2I_MM(x, y))
        fp.SetOrientationDegrees(angle)
        board.Add(fp)
        for pad in fp.Pads():
            pads[ref, pad.GetNumber()] = pad

    nets = {
        net.attrib["name"]: {(n.attrib["ref"], n.attrib["pin"]) for n in net.findall("node")}
        for net in design.findall("nets/net")
    }
    if nets != CONNECTIONS or set(pads) != set().union(*nets.values()):
        raise ValueError(f"Unexpected LED connectivity: {nets}")
    for name, endpoints in nets.items():
        net = p.NETINFO_ITEM(board, name)
        board.Add(net)
        first, last = [pads[key] for key in sorted(endpoints)]
        first.SetNet(net)
        last.SetNet(net)
        points = [first.GetPosition(), last.GetPosition()]
        if name == "/GND":
            # D1 cathode down to the return channel, then back to J1.2.
            a, b = points
            bend = p.FromMM(1)
            points = [a, p.VECTOR2I(a.x, b.y - bend), p.VECTOR2I(a.x - bend, b.y), b]
        for start, end in zip(points, points[1:], strict=False):
            track = p.PCB_TRACK(board)
            track.SetLayer(p.F_Cu)
            track.SetWidth(p.FromMM(0.3))
            track.SetStart(start)
            track.SetEnd(end)
            track.SetNet(net)
            board.Add(track)
    if not p.SaveBoard(target, board):
        raise OSError("KiCad failed to save the board")
    saved = p.LoadBoard(target)
    actual = {
        (f.GetReference(), pad.GetNumber()): pad.GetNetname()
        for f in saved.GetFootprints()
        for pad in f.Pads()
    }
    if actual != {key: name for name, keys in nets.items() for key in keys}:
        raise ValueError("Pad network mismatch after reopening board")


if __name__ == "__main__":
    build(*sys.argv[1:])

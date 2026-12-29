"""Read the finished outline and contact geometry with KiCad Python."""

import json
import sys
from pathlib import Path

import pcbnew as p


def geometry(path):
    board = p.LoadBoard(path)
    edges = [obj for obj in board.GetDrawings() if obj.GetLayer() == p.Edge_Cuts]
    if not edges:
        raise ValueError("Missing outline")
    # Remove stroke thickness in memory before measuring mechanical extents.
    for obj in edges:
        obj.SetWidth(0)
    box = board.GetBoardEdgesBoundingBox()
    pads = []
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            x, y = p.ToMM(pad.GetPosition() - box.GetOrigin())
            pads.append(
                {
                    "ref": fp.GetReference(),
                    "number": pad.GetNumber(),
                    "net": pad.GetNetname(),
                    "x": x,
                    "y": y,
                    "size": p.ToMM(pad.GetSize()),
                    "back": pad.GetLayerSet().Contains(p.B_Cu),
                    "exposed": pad.GetLayerSet().Contains(p.B_Mask),
                }
            )
    return {"size": p.ToMM(box.GetSize()), "pads": pads}


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(json.dumps(geometry(sys.argv[1])), encoding="utf-8")

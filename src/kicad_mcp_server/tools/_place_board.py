"""Standalone KiCad Python worker. Internal placement coordinates are mm."""

import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from uuid import UUID


def placement(sizes, groups, width, height, fixed=None, reserved=(), edges=None):
    """Pack visible bounding boxes using shared nets, edge and center anchors."""
    links = {ref: Counter() for ref in sizes}
    for group in groups:
        for ref in group:
            links[ref].update(group - {ref})
    edges = edges or {}
    if edges.keys() - sizes.keys():
        raise ValueError("Unknown edge preference reference")
    placed = {}
    remaining = set(sizes)
    margin, gap = 1.5, 1.0
    for ref, (x, y) in sorted((fixed or {}).items()):
        w, h = sizes[ref]
        if not fits((x, y, w, h), [*reserved, *placed.values()], width, height, margin, gap):
            raise ValueError(f"Fixed footprint {ref} outside margins or overlapping another")
        placed[ref] = x, y, w, h
        remaining.remove(ref)
    while remaining:

        def priority(ref):
            return (
                not ref.startswith("J"),
                -sum(links[ref][r] for r in placed),
                -sum(links[ref].values()),
                -sizes[ref][0] * sizes[ref][1],
                ref,
            )

        ref = min(remaining, key=priority)
        w, h = sizes[ref]
        xs = {margin, (width - w) / 2, width - w - margin}
        ys = {margin, (height - h) / 2, height - h - margin}
        for x, y, a, b in [*reserved, *placed.values()]:
            xs.update((x - w - gap, x + a + gap, x + (a - w) / 2))
            ys.update((y - h - gap, y + b + gap, y + (b - h) / 2))
        candidates = []
        for x in xs:
            for y in ys:
                if not fits(
                    (x, y, w, h), [*reserved, *placed.values()], width, height, margin, gap
                ):
                    continue
                cx, cy = x + w / 2, y + h / 2
                score = sum(
                    links[ref][other] * (abs(cx - u - a / 2) + abs(cy - v - b / 2))
                    for other, (u, v, a, b) in placed.items()
                )
                score += 0.2 * (abs(cx - width / 2) + abs(cy - height / 2))
                edge = edges.get(ref, "left" if ref.startswith("J") else None)
                if edge:
                    score += (
                        10
                        * {"left": x, "right": width - x - w, "top": y, "bottom": height - y - h}[
                            edge
                        ]
                    )
                candidates.append((score, x, y))
        if not candidates:
            raise ValueError(f"No placement for {ref}; try a larger board")
        _, x, y = min(candidates)
        placed[ref] = x, y, w, h
        remaining.remove(ref)
    return placed


def fits(box, obstacles, width, height, margin, gap):
    x, y, w, h = box
    if min(x, y, width - x - w, height - y - h) < margin - 1e-6:
        return False
    return not any(
        x + w + gap > u + 1e-6
        and u + a + gap > x + 1e-6
        and y + h + gap > v + 1e-6
        and v + b + gap > y + 1e-6
        for u, v, a, b in obstacles
    )


def refine_capacitors(
    p, board, width, height, targets, ground, reserved=(), mode="translate", origin=(100, 80)
):
    """Move only nominated two-pad capacitors, keeping all other anchors fixed."""
    parts = {f.GetReference(): f for f in board.GetFootprints()}

    def point(item):
        x, y = p.ToMM(item.GetPosition())
        return x - origin[0], y - origin[1]

    def bounds(box):
        x, y = p.ToMM(box.GetOrigin())
        return x - origin[0], y - origin[1], p.ToMM(box.GetWidth()), p.ToMM(box.GetHeight())

    obstacles = list(reserved) + [
        bounds(t.GetBoundingBox()) for t in board.GetDrawings() if t.GetLayer() == p.F_SilkS
    ]
    results = {}
    for ref, target in sorted(targets.items()):
        owner, _, pin = target.rpartition(".")
        if ref not in parts or owner not in parts or owner in targets or not ref.startswith("C"):
            raise ValueError(f"Invalid capacitor target {ref} -> {target}")
        cap = parts[ref]
        if cap.IsLocked() and mode != "original":
            raise ValueError(f"Cannot move locked capacitor {ref}")
        pins = [pad for pad in parts[owner].Pads() if pad.GetNumber() == pin]
        pads = list(cap.Pads())
        if len(pins) != 1 or len(pads) != 2 or not ground:
            raise ValueError(f"Expected one target pin and a two-pad capacitor for {ref}")
        rail = pins[0].GetNetname()
        by_net = {pad.GetNetname(): pad for pad in pads}
        if not rail or rail == ground or set(by_net) != {rail, ground}:
            raise ValueError(f"{ref} must connect {rail} and {ground} for {target}")
        goal = point(pins[0])
        supply = point(by_net[rail])
        returns = [point(pad) for pad in parts[owner].Pads() if pad.GetNetname() == ground]
        if not returns:
            raise ValueError(f"No {ground} pad on target {owner}")
        gnd = point(by_net[ground])
        start = point(cap)
        boxes = obstacles + [
            bounds(f.GetBoundingBox(True, False)) for name, f in parts.items() if name != ref
        ]
        before = math.dist(supply, goal)
        ground_before = min(math.dist(gnd, r) for r in returns)
        candidates = []
        initial = cap.GetOrientationDegrees()
        turns = {"original": (), "translate": (0,), "rotate": (0, 90, 180, 270)}[mode]
        if mode == "original":
            if not fits(bounds(cap.GetBoundingBox(True, False)), reserved, width, height, 0, 0):
                raise ValueError(f"Original {ref} overlaps reserved area or board edge")
            candidates.append((before + ground_before, before, 0, 0, 0))
        for turn in turns:
            cap.SetOrientationDegrees(initial + turn)
            supply = point(by_net[rail])
            gnd = point(by_net[ground])
            x, y, w, h = bounds(cap.GetBoundingBox(True, False))
            dx, dy = supply[0] - x, supply[1] - y
            # Probe box boundaries and pad alignments on both ends of the capacitor.
            xs = {1.5, width - w - 1.5, goal[0] - dx, x}
            ys = {1.5, height - h - 1.5, goal[1] - dy, y}
            for gx, gy in returns:
                xs.add(x + gx - gnd[0])
                ys.add(y + gy - gnd[1])
            for u, v, a, b in boxes:
                xs.update((u - w - 0.5, u + a + 0.5))
                ys.update((v - h - 0.5, v + b + 0.5))
            for u in xs:
                for v in ys:
                    power = math.dist((u + dx, v + dy), goal)
                    if power > before + 1e-6 or not fits(
                        (u, v, w, h), boxes, width, height, 1.5, 0.5
                    ):
                        continue
                    back = min(math.dist((u - x + gnd[0], v - y + gnd[1]), r) for r in returns)
                    if back <= ground_before + 1e-6:
                        candidates.append((power + back, power, turn, u - x, v - y))
        if not candidates:
            raise ValueError(f"No legal non-increasing placement for {ref}")
        _, _, turn, shift_x, shift_y = min(candidates)
        if mode != "original":
            cap.SetOrientationDegrees(initial + turn)
            cap.SetPosition(
                p.VECTOR2I_MM(origin[0] + start[0] + shift_x, origin[1] + start[1] + shift_y)
            )
        results[ref] = {
            "target": target,
            "rotation_deg": turn,
            "position_mm": [round(v, 6) for v in point(cap)],
            "net": rail,
            "before_mm": round(before, 4),
            "after_mm": round(math.dist(point(by_net[rail]), goal), 4),
            "ground_before_mm": round(ground_before, 4),
            "ground_after_mm": round(min(math.dist(point(by_net[ground]), r) for r in returns), 4),
        }
    return results


def build(xml, libraries, target, width, height, options_json="{}"):
    import pcbnew as p

    design = ET.parse(xml)
    parts = design.findall("components/comp")
    if len(design.findall("design/sheet")) != 1 or not 1 <= len(parts) <= 18:
        raise ValueError("Expected one sheet and 1-18 components")
    board = p.NewBoard(target)
    corners = [(100, 80), (100 + width, 80), (100 + width, 80 + height), (100, 80 + height)]
    for start, end in zip(corners, corners[1:] + corners[:1], strict=True):
        edge = p.PCB_SHAPE(board)
        edge.SetShape(p.SHAPE_T_SEGMENT)
        edge.SetLayer(p.Edge_Cuts)
        edge.SetWidth(p.FromMM(0.05))
        edge.SetStart(p.VECTOR2I_MM(*start))
        edge.SetEnd(p.VECTOR2I_MM(*end))
        board.Add(edge)

    footprints, sizes, pads = {}, {}, {}
    for part in parts:
        ref = part.attrib["ref"]
        identifier = part.findtext("footprint") or ""
        if ref in footprints or not re.fullmatch(
            r"[A-Za-z0-9_][A-Za-z0-9_.+-]*:[A-Za-z0-9_+.,()-]+", identifier
        ):
            raise ValueError(f"Duplicate reference or unsupported footprint: {ref} {identifier}")
        library, name = identifier.split(":")
        fp = p.FootprintLoad(str(Path(libraries) / f"{library}.pretty"), name)
        if not fp:
            raise ValueError(f"Missing footprint {identifier}")
        fp.SetFPIDAsString(identifier)
        fp.SetReference(ref)
        fp.SetValue(part.findtext("value"))
        path = p.KIID_PATH()
        path.append(p.KIID(str(UUID(part.findtext("tstamps")))))
        fp.SetPath(path)
        fp.SetSheetfile(Path(target).with_suffix(".kicad_sch").name)
        board.Add(fp)
        footprints[ref] = fp
        box = fp.GetBoundingBox(True, False)
        sizes[ref] = p.ToMM(box.GetWidth()), p.ToMM(box.GetHeight())
        for pad in fp.Pads():
            if pad.GetNumber():
                pads.setdefault((ref, pad.GetNumber()), []).append(pad)

    expected, groups = {}, []
    for entry in design.findall("nets/net"):
        name = entry.attrib["name"]
        net = p.NETINFO_ITEM(board, name)
        board.Add(net)
        group = set()
        for node in entry.findall("node"):
            key = node.attrib["ref"], node.attrib["pin"]
            if key not in pads or key in expected:
                raise ValueError(f"Missing or repeated pad {key}")
            for pad in pads[key]:
                pad.SetNet(net)
            expected[key] = name
            group.add(key[0])
        groups.append(group)
    if pads.keys() != expected.keys():
        raise ValueError(f"Unmapped footprint pads: {sorted(pads.keys() - expected.keys())}")
    options = json.loads(options_json)
    fixed = {}
    for ref, (x, y) in options.get("fixed", {}).items():
        if ref not in footprints:
            raise ValueError(f"Unknown fixed reference {ref}")
        fp = footprints[ref]
        dx, dy = p.ToMM(fp.GetBoundingBox(True, False).GetOrigin() - fp.GetPosition())
        fixed[ref] = (x + dx, y + dy)
    reserved = options.get("reserved", [])
    boxes = placement(sizes, groups, width, height, fixed, reserved, options.get("edges"))
    positions = {}
    for ref, (x, y, _, _) in boxes.items():
        fp = footprints[ref]
        box = fp.GetBoundingBox(True, False)
        fp.SetPosition(fp.GetPosition() + p.VECTOR2I_MM(100 + x, 80 + y) - box.GetOrigin())
    distances = refine_capacitors(
        p,
        board,
        width,
        height,
        options.get("targets", {}),
        options.get("ground"),
        reserved=reserved,
    )
    for ref, fp in footprints.items():
        positions[ref] = [
            round(p.ToMM(fp.GetPosition().x) - 100, 5),
            round(p.ToMM(fp.GetPosition().y) - 80, 5),
        ]
    if not p.SaveBoard(target, board):
        raise OSError("Unable to save board")
    saved = p.LoadBoard(target)
    actual = Counter(
        (fp.GetReference(), pad.GetNumber(), pad.GetNetname())
        for fp in saved.GetFootprints()
        for pad in fp.Pads()
        if pad.GetNumber()
    )
    if actual != Counter({(*key, expected[key]): len(group) for key, group in pads.items()}):
        raise ValueError("Saved board pad nets differ from schematic")
    Path(target).with_suffix(".placement.json").write_text(
        json.dumps(
            {
                "positions_mm": positions,
                "reserved_mm": reserved,
                "preferred_edges": options.get("edges", {}),
                "nets": len(groups),
                "pads": sum(actual.values()),
                "capacitor_distances": distances,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    build(*sys.argv[1:4], float(sys.argv[4]), float(sys.argv[5]), *sys.argv[6:])

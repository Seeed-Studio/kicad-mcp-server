"""Read-only geometry checks for the small rectangular boards made by this server."""

import json
import math
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path


def inspect_board(path, ground, power_widths, gap):
    import pcbnew as p

    board = p.LoadBoard(path)
    count = board.GetCopperLayerCount()
    if count not in (2, 4, 6):
        raise ValueError("Review supports 2/4/6 copper layers")
    layers = [p.F_Cu, *[getattr(p, f"In{i}_Cu") for i in range(1, count - 1)], p.B_Cu]
    findings = []
    boxes = {}
    pads = defaultdict(list)

    def warn(code, **context):
        findings.append(dict(code=code, **context))

    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if ref in boxes:
            raise ValueError(f"Duplicate reference {ref}")
        for pad in fp.Pads():
            pads[pad.GetNetname()].append((ref, pad))
        box = fp.GetBoundingBox(False, False)
        boxes[ref] = (
            fp.GetLayer(),
            *(p.ToMM(v) for v in (box.GetLeft(), box.GetTop(), box.GetRight(), box.GetBottom())),
        )
    for a, b in combinations(sorted(boxes), 2):
        side, x, y, u, v = boxes[a]
        other, i, j, k, m = boxes[b]
        if side == other:
            distance = math.hypot(max(x - k, i - u, 0), max(y - m, j - v, 0))
            if distance < gap:
                warn("footprint_gap", refs=[a, b], gap_mm=round(distance, 4), target_mm=gap)

    zones = {
        layer: [
            z
            for z in board.Zones()
            if z.GetNetname() == ground
            and z.GetLayerSet().Contains(layer)
            and z.HasFilledPolysForLayer(layer)
        ]
        for layer in layers
    }
    for layer in layers:
        if not zones[layer]:
            warn("missing_filled_ground", layer=board.GetLayerName(layer), net=ground)
    stats = {}
    joints = defaultdict(list)
    vias = segments = samples = missing = 0
    for obj in board.GetTracks():
        name = obj.GetNetname()
        if isinstance(obj, p.PCB_VIA):
            vias += 1
            continue
        layer = obj.GetLayer()
        start, end = tuple(obj.GetStart()), tuple(obj.GetEnd())
        where = {
            "net": name,
            "layer": board.GetLayerName(layer),
            "start_mm": list(p.ToMM(obj.GetStart())),
        }
        width = p.ToMM(obj.GetWidth())
        length = p.ToMM(obj.GetLength())
        row = stats.setdefault(name, {"length_mm": 0, "min_width_mm": width})
        row["length_mm"] += length
        row["min_width_mm"] = min(width, row["min_width_mm"])
        segments += 1
        if name in power_widths and width < power_widths[name]:
            warn("below_power_width", **where, width_mm=width, target_mm=power_widths[name])
        if isinstance(obj, p.PCB_ARC):
            warn("arc_not_sampled", **where)
            continue
        dx, dy = end[0] - start[0], end[1] - start[1]
        if dx and dy and abs(abs(dx) - abs(dy)) > 1:
            warn("off_45_grid", **where)
        if not dx and not dy:
            warn("zero_length", **where)
            continue
        joints[name, layer, start].append((dx, dy))
        joints[name, layer, end].append((-dx, -dy))
        if name == ground:
            continue
        adjacent = [v for i, v in enumerate(layers) if abs(i - layers.index(layer)) == 1]
        where["reference_layers"] = [board.GetLayerName(v) for v in adjacent]
        steps = max(1, math.ceil(length / 0.25))
        misses = 0
        near_pads = set()
        near_count = 0
        for n in range(steps):
            fraction = (n + 0.5) / steps
            point = p.VECTOR2I(round(start[0] + fraction * dx), round(start[1] + fraction * dy))
            if not any(
                z.HitTestFilledArea(opposite, point)
                for opposite in adjacent
                for z in zones[opposite]
            ):
                misses += 1
                for ref, pad in pads[name]:
                    if any(pad.GetLayerSet().Contains(v) for v in adjacent) and pad.HitTest(
                        point, p.FromMM(0.3)
                    ):
                        near_pads.add(f"{ref}.{pad.GetNumber()}")
                        near_count += 1
                        break
                if misses == 1:
                    first = list(p.ToMM(point))
        samples += steps
        missing += misses
        if misses:
            warn(
                "reference_gap",
                **where,
                first_gap_mm=first,
                missing_samples=misses,
                samples=steps,
                nearby_pads=sorted(near_pads),
                near_pad_samples=near_count,
            )
    for (net, layer, point), vectors in joints.items():
        if len(vectors) == 2 and sum(a * b for a, b in zip(*vectors, strict=True)) >= 0:
            warn(
                "tight_bend",
                inside_pad=any(
                    pad.GetLayerSet().Contains(layer) and pad.HitTest(p.VECTOR2I(*point))
                    for _, pad in pads[net]
                ),
                net=net,
                layer=board.GetLayerName(layer),
                point_mm=[p.ToMM(x) for x in point],
            )
    for name in power_widths.keys() - stats.keys():
        warn("power_track_not_found", net=name)
    for row in stats.values():
        row["length_mm"] = round(row["length_mm"], 4)
    return {
        "footprints": len(boxes),
        "segments": segments,
        "vias": vias,
        "tracks_by_net": stats,
        "ground_net": ground,
        "copper_layers": count,
        "filled_ground_layers": [board.GetLayerName(layer) for layer in layers if zones[layer]],
        "reference_samples": samples,
        "missing_reference_samples": missing,
        "advisories": findings,
    }


if __name__ == "__main__":
    result = inspect_board(sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), float(sys.argv[4]))
    Path(sys.argv[5]).write_text(json.dumps(result, indent=2), encoding="utf-8")

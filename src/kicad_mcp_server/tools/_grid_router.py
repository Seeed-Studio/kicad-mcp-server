"""Multilayer grid routing worker, launched with KiCad Python."""

import heapq
import json
import math
import re
import sys
from pathlib import Path

STEP = 0.2
WIDTH = 0.25
CLEARANCE = 0.25
VIA = 0.65
DRILL = 0.3
MOVES = [(x, y) for x in (-1, 0, 1) for y in (-1, 0, 1) if x or y]


def search(start, goal, limits, blocked, no_via, plated=frozenset(), ground_penalty=0):
    """Octile A* with an extra cost for bends and through vias."""

    def estimate(point):
        dx, dy = abs(goal[0] - point[0]), abs(goal[1] - point[1])
        via_needed = point[2] != goal[2] and not plated
        return 10 * max(dx, dy) + 4 * min(dx, dy) + (200 if via_needed else 0)

    def free(x, y, z):
        return 0 <= x <= limits[0] and 0 <= y <= limits[1] and (x, y) not in blocked[z]

    if not free(*start) or not free(*goal):
        raise ValueError("Pad inaccessible at routing clearance")
    queue = [(estimate(start), 0, start)]
    costs = {start: 0}
    parent = {}
    while queue:
        _, cost, point = heapq.heappop(queue)
        if cost != costs[point]:
            continue
        if point == goal:
            path = [goal]
            while path[-1] != start:
                path.append(parent[path[-1]])
            return path[::-1]
        x, y, z = point
        prev = parent.get(point, point)
        for dx, dy in [*MOVES, (0, 0)]:
            if dx or dy:
                dest = (x + dx, y + dy, z)
                if dx and dy and (not free(x + dx, y, z) or not free(x, y + dy, z)):
                    continue
                extra = 14 if dx and dy else 10
                # Opposite-layer obstacles approximate where a later ground pour may be cut.
                if len(blocked) == 2 and ground_penalty and dest[:2] in blocked[1 - z]:
                    extra += ground_penalty
                if prev[2] == z and prev != point and (x - prev[0], y - prev[1]) != (dx, dy):
                    # A nonpositive dot product means a 90-degree turn or a
                    # sharper reversal. Keep it available for narrow escapes.
                    dot = (x - prev[0]) * dx + (y - prev[1]) * dy
                    extra += 18 if dot > 0 else 140
            else:
                if (x, y) in no_via and (x, y) not in plated:
                    continue
                for side in range(len(blocked)):
                    dest = (x, y, side)
                    new = cost + (0 if (x, y) in plated else 200)
                    if side != z and new < costs.get(dest, math.inf) and free(*dest):
                        costs[dest] = new
                        parent[dest] = point
                        heapq.heappush(queue, (new + estimate(dest), new, dest))
                continue
            new = cost + extra
            if new < costs.get(dest, math.inf) and free(*dest):
                costs[dest] = new
                parent[dest] = point
                heapq.heappush(queue, (new + estimate(dest), new, dest))
    raise ValueError("No legal grid path found")


def corners(path):
    result = [path[0]]
    for a, b, c in zip(path, path[1:], path[2:], strict=False):
        if any(2 * v != u + w for u, v, w in zip(a, b, c, strict=True)):
            result.append(b)
    result.append(path[-1])
    return result


def grow(cells, x, y, rx, ry):
    for i in range(math.ceil(x - rx), math.floor(x + rx) + 1):
        for j in range(math.ceil(y - ry), math.floor(y + ry) + 1):
            cells.add((i, j))


def rectangle(board, p):
    edges = [i for i in board.GetDrawings() if i.GetLayer() == p.Edge_Cuts]
    if len(edges) != 4 or any(i.GetShape() != p.SHAPE_T_SEGMENT for i in edges):
        raise ValueError("Expected four straight board edges")
    lines = {frozenset((tuple(e.GetStart()), tuple(e.GetEnd()))) for e in edges}
    points = set().union(*lines)
    xs, ys = zip(*points, strict=True)
    if (
        len(lines) != 4
        or len(points) != 4
        or len(set(xs)) != 2
        or len(set(ys)) != 2
        or any(
            len(line) != 2 or len({x for x, y in line}) == len({y for x, y in line})
            for line in lines
        )
    ):
        raise ValueError("Expected an axis-aligned rectangular outline")
    return tuple(p.ToMM(v) for v in (min(xs), min(ys), max(xs), max(ys)))


class RoutingError(ValueError):
    def __init__(self, name, start, end, reason):
        super().__init__(f"{name}: {reason}")
        self.ends = (start, end)


def plan_with_retries(order, priority, plan):
    plans, repairs = {}, []
    attempts = 0
    for name in order:
        try:
            plans[name] = plan(name, plans)
        except RoutingError as failure:
            ends = failure.ends

            def distance(net, plans=plans, ends=ends):
                return min(
                    math.dist(point, end)
                    for path in plans[net][0]
                    for point in path
                    for end in ends
                )

            movable = sorted((n for n in plans if n not in priority), key=distance)
            for victim in movable[: 4 - attempts]:
                attempts += 1
                trial = plans.copy()
                del trial[victim]
                try:
                    trial[name] = plan(name, trial)
                    trial[victim] = plan(victim, trial)
                except RoutingError:
                    continue
                plans = trial
                repairs.append({"blocked": name, "rerouted": victim, "attempt": attempts})
                break
            else:
                raise
    return plans, repairs


def stitch_site(signal, returns, keepout, limits, filled):
    # Skip transitions within 2 mm of an existing through-ground connection.
    if any(math.dist(signal, point) <= 10 for point in returns):
        return None
    x, y = signal
    offsets = sorted(
        (dx * dx + dy * dy, dx, dy)
        for dx in range(-10, 11)
        for dy in range(-10, 11)
        if 36 <= dx * dx + dy * dy <= 100
    )
    for _, dx, dy in offsets:
        xy = (x + dx, y + dy)
        if not (0 <= xy[0] <= limits[0] and 0 <= xy[1] <= limits[1]):
            continue
        if xy in keepout or any(math.dist(xy, point) < 6 for point in returns):
            continue
        if filled(xy):
            return xy
    return None


def amplifier_escape(fp, p, board, ox, oy, groups, nets):
    """Local escapes for the unrotated 3x3 TQFN on the Media board."""
    x, y = p.ToMM(fp.GetPosition())
    pins = {int(pad.GetNumber()): pad for pad in fp.Pads() if pad.GetNumber()}
    if set(pins) != set(range(1, 18)) or fp.GetOrientationDegrees() != 0:
        raise ValueError("Expected unrotated MAX98357A TQFN-16 with EP")
    for shared in ((3, 11, 15, 17), (4, 7, 8)):
        if len({pins[i].GetNetname() for i in shared}) != 1:
            raise ValueError("Unsupported MAX98357A supply configuration")
    obstacles = []
    count = 0

    def trace(pin, points, width=0.25, exit=True):
        nonlocal count
        net = pins[pin].GetNetname()
        nets[net] = pins[pin].GetNet()
        for (a, b), (c, d) in zip(points, points[1:], strict=False):
            item = p.PCB_TRACK(board)
            item.SetStart(p.VECTOR2I_MM(x + a, y + b))
            item.SetEnd(p.VECTOR2I_MM(x + c, y + d))
            item.SetLayer(p.F_Cu)
            item.SetWidth(p.FromMM(width))
            item.SetNet(nets[net])
            board.Add(item)
            count += 1
            obstacles.append(
                (
                    net,
                    (x + (a + c) / 2 - ox) / STEP,
                    (y + (b + d) / 2 - oy) / STEP,
                    (abs(c - a) + width) / 2 / STEP,
                    (abs(d - b) + width) / 2 / STEP,
                    [0],
                )
            )
        if exit:
            a, b = points[-1]
            groups.setdefault(net, []).append(
                (round((x + a - ox) / STEP), round((y + b - oy) / STEP), 0)
            )

    trace(1, [(-1.45, -0.75), (-2.15, -0.75), (-2.6, -1.2), (-3, -1.2)])
    trace(3, [(-1.45, 0.25), (0, 0.25)], exit=False)
    trace(11, [(1.45, -0.25), (0, -0.25)], exit=False)
    trace(15, [(-0.25, 0), (-0.25, -2.35), (0, -2.6), (0, -3.8)])
    trace(4, [(-1.45, 0.9), (-2.1, 0.9), (-2.4, 1.2), (-3, 1.2)], 0.5)
    trace(7, [(0.4, 1.45), (0.75, 1.45)], 0.5, False)
    trace(8, [(0.75, 1.45), (0.75, 2.35), (0.8, 2.4), (0.8, 2.8)], 0.5)
    trace(9, [(1.45, 0.75), (2.15, 0.75), (2.6, 1.2), (3, 1.2)])
    trace(10, [(1.45, 0.25), (2.15, 0.25), (2.6, -0.2), (3, -0.2)])
    trace(14, [(0.25, -1.45), (0.25, -2.05), (1.2, -3)])
    trace(16, [(-0.75, -1.45), (-0.75, -2.15), (-1.6, -3)])
    return count, obstacles


def dogbone_site(point, balls, used):
    """Try diagonal half-pitch offsets. Dimensions in mm, circular lands only."""
    x, y = point
    pitch = min((math.dist(point, q) for q in balls if point != q), default=0)
    if pitch < 1.0 or pitch > 2.54:
        raise ValueError("Unsupported BGA pitch for standard through vias")
    for dx, dy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
        site = x + dx * pitch / 2, y + dy * pitch / 2
        if any(math.dist(site, q) < 0.25 + r + CLEARANCE for q, r in balls.items()):
            continue
        if all(math.dist(site, q) >= 0.5 + CLEARANCE for q in used):
            return site
    raise ValueError("No BGA dogbone with 0.25 mm pad clearance")


def fanout(board, p, fp, ids, widths, ox, oy, layers, used, escapes):
    balls = {}
    points = {}
    for pad in fp.Pads():
        if pad.GetShape() != p.PAD_SHAPE_CIRCLE or pad.GetAttribute() != p.PAD_ATTRIB_SMD:
            raise ValueError("Fanout expects a regular circular SMD ball array")
        point = tuple(p.ToMM(pad.GetPosition()))
        balls[point] = p.ToMM(pad.GetSize().x) / 2
        points[pad.GetNumber()] = pad
    if len(points) < 4 or not ids or len(set(ids)) != len(ids) or not set(ids) <= points.keys():
        raise ValueError("Expected unique ball IDs on the selected BGA")
    result = {}
    for number in ids:
        pad = points[number]
        net = pad.GetNetname()
        if not net or net.startswith("unconnected-"):
            raise ValueError(f"Unassigned BGA ball {number}")
        start = tuple(p.ToMM(pad.GetPosition()))
        site = dogbone_site(start, balls, used)
        used.append(site)
        track = p.PCB_TRACK(board)
        track.SetLayer(p.F_Cu)
        track.SetStart(pad.GetPosition())
        track.SetEnd(p.VECTOR2I_MM(*site))
        width = widths.get(net, WIDTH)
        track.SetWidth(p.FromMM(width))
        via = p.PCB_VIA(board)
        via.SetPosition(track.GetEnd())
        via.SetLayerPair(p.F_Cu, p.B_Cu)
        via.SetWidth(p.FromMM(0.5))
        via.SetDrill(p.FromMM(0.3))
        for item in (via, track):
            item.SetNet(pad.GetNet())
            board.Add(item)
        x, y = (site[0] - ox) / STEP, (site[1] - oy) / STEP
        escapes.append((net, x, y, 0.25 / STEP, 0.25 / STEP, list(range(len(layers)))))
        radius = (width + abs(start[0] - site[0])) / 2 / STEP
        escapes.append(
            (
                net,
                (x + (start[0] - ox) / STEP) / 2,
                (y + (start[1] - oy) / STEP) / 2,
                radius,
                radius,
                [0],
            )
        )
        result[number] = site
    return result


def pair_geometry(endpoints, width, gap, tune=True, offset=0):
    """Build opposing 45-degree fanouts around a shared straight F.Cu corridor."""

    def length(path):
        return sum(math.dist(a, b) for a, b in zip(path, path[1:], strict=False))

    if len(endpoints) != 2 or any(len(pts) != 2 for pts in endpoints.values()):
        raise ValueError("Each pair member must have exactly two pads")
    vertical = all(abs(a[1] - b[1]) > abs(a[0] - b[0]) for a, b in endpoints.values())

    def axis(point):
        return point[::-1] if vertical else point

    ordered = {name: sorted(axis(pt) for pt in pts) for name, pts in endpoints.items()}
    upper, lower = sorted(ordered, key=lambda n: ordered[n][0][1])
    pitch = width + gap
    center = sum(pt[1] for pts in ordered.values() for pt in pts) / 4
    lanes = {upper: center - pitch / 2, lower: center + pitch / 2}
    start = max(pts[0][0] for pts in ordered.values()) + 1.6
    end = min(pts[1][0] for pts in ordered.values()) - 1.6
    paths = {}
    for name, (a, b) in ordered.items():
        y = lanes[name]
        sign = -1 if name == upper else 1
        if any((pt[1] - y) * sign < 0 for pt in (a, b)):
            raise ValueError("Crossed pair or incompatible pad pitch")
        paths[name] = [
            a,
            (start, a[1]),
            (start + abs(a[1] - y), y),
            (end - abs(b[1] - y), y),
            (end, b[1]),
            b,
        ]
    left = max(path[2][0] for path in paths.values())
    right = min(path[3][0] for path in paths.values())
    if right - left < 2:
        raise ValueError("Pair needs a longer open corridor")
    first, second = sorted(paths, key=lambda n: length(paths[n]))
    skew = length(paths[second]) - length(paths[first])
    if tune and skew > 0.00001:
        height = skew / (2 * (math.sqrt(2) - 1))
        if 2 * height + 3 > right - left or height > 6:
            raise ValueError("Length compensation does not fit pair corridor")
        x = (left + right) / 2 + offset * (right - left - 2 * height - 3) / 2
        y = lanes[first]
        peak = y + (-height if first == upper else height)
        paths[first][3:3] = [
            (x - height - 0.5, y),
            (x - 0.5, peak),
            (x + 0.5, peak),
            (x + height + 0.5, y),
        ]
    return {name: [axis(pt) for pt in path] for name, path in paths.items()}, skew


def route_pair(board, p, names, width, gap, tune, ox, oy, pads, groups, offset):
    points = {name: [] for name in names}
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetname() in points:
                if not pad.GetLayerSet().Contains(p.F_Cu):
                    raise ValueError("Pair pads must be on F.Cu")
                points[pad.GetNetname()].append(tuple(p.ToMM(pad.GetPosition())))
    paths, skew = pair_geometry(points, width, gap, tune, offset)
    lengths = {}
    tracks = {name: [] for name in paths}
    count = 0
    for name, path in paths.items():
        groups[name] = []
        lengths[name] = 0
        for a, b in zip(path, path[1:], strict=False):
            item = p.PCB_TRACK(board)
            item.SetStart(p.VECTOR2I_MM(*a))
            item.SetEnd(p.VECTOR2I_MM(*b))
            if item.GetStart() == item.GetEnd():
                continue
            item.SetWidth(p.FromMM(width))
            item.SetLayer(p.F_Cu)
            item.SetNet(board.FindNet(name))
            board.Add(item)
            count += 1
            tracks[name].append(
                (
                    list(p.ToMM(item.GetStart())),
                    list(p.ToMM(item.GetEnd())),
                    p.ToMM(item.GetWidth()),
                    "F.Cu",
                )
            )
            lengths[name] += p.ToMM(item.GetLength())
            n = math.ceil(math.dist(a, b) / STEP)
            for i in range(n + 1):
                x, y = [v + (w - v) * i / n for v, w in zip(a, b, strict=True)]
                radius = width / 2 / STEP
                pads.append((name, (x - ox) / STEP, (y - oy) / STEP, radius, radius, [0]))
    return count, {
        "paths_mm": tracks,
        "length_mm": lengths,
        "initial_skew_mm": skew,
        "final_skew_mm": abs(lengths[names[0]] - lengths[names[1]]),
        "target_gap_mm": gap,
    }


def expand_stackup(text, count):
    """Replace only the default 1.6 mm two-layer dielectric on generated copies."""
    if "(stackup" not in text:
        return text
    pattern = r'\(layer "dielectric 1"\s+\(type "core"\)\s+\(thickness 1\.51\)\s+\(material "FR4"\)\s+\(epsilon_r 4\.5\)\s+\(loss_tangent 0\.02\)\s*\)'
    thicknesses = {4: [0.2, 1.04, 0.2], 6: [0.15, 0.35, 0.37, 0.35, 0.15]}[count]
    rows = []
    for i, t in enumerate(thicknesses, 1):
        kind = "prepreg" if i % 2 else "core"
        rows.append(
            f'(layer "dielectric {i}" (type "{kind}") (thickness {t}) (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))'
        )
        if i < count - 1:
            rows.append(f'(layer "In{i}.Cu" (type "copper") (thickness 0.035))')
    updated, n = re.subn(pattern, "\n".join(rows), text)
    if n != 1 or "(thickness 1.6)" not in text:
        raise ValueError(
            "Custom stackup: set the desired copper layers and dielectric in KiCad first"
        )
    return updated


def route(
    target,
    ground,
    widths_json="{}",
    strategy="balanced",
    priority_json="[]",
    stitch_limit="0",
    placement_json="{}",
    copper_layers="0",
    pair_json="{}",
    bga_json="{}",
):
    import pcbnew as p

    board = p.LoadBoard(target)
    original = board.GetCopperLayerCount()
    count = int(copper_layers) or original
    if (
        count not in (2, 4, 6)
        or original not in (2, count)
        or len(board.GetTracks())
        or len(board.Zones())
    ):
        raise ValueError(
            "Expected an unrouted 2/4/6-layer board without zones. Only two-layer copies can change stack."
        )
    if original != count:
        board.SetCopperLayerCount(count)
    stack = [p.F_Cu, *[getattr(p, f"In{i}_Cu") for i in range(1, count - 1)], p.B_Cu]
    planes = stack[1:2] if ground and count > 2 else []
    if ground and count == 6:
        planes.append(stack[-2])
    left, top, right, bottom = rectangle(board, p)
    limits = (math.floor((right - left - 2) / STEP), math.floor((bottom - top - 2) / STEP))
    if min(limits) < 1 or max(limits) > 400:
        raise ValueError("Use a small board up to 82 mm per side")
    placement = json.loads(placement_json)
    distances = {}
    if placement:
        from _place_board import refine_capacitors

        distances = refine_capacitors(
            p,
            board,
            right - left,
            bottom - top,
            placement["targets"],
            ground,
            reserved=placement["reserved"],
            mode=placement["mode"],
            origin=(left, top),
        )
    ox, oy = left + 1, top + 1

    def pos(node):
        return p.VECTOR2I_MM(ox + STEP * node[0], oy + STEP * node[1])

    layers = [layer for layer in stack if layer not in planes]
    bga = json.loads(bga_json)
    widths = json.loads(widths_json)
    sites, fanouts = [], {}
    escaped_nets = set()
    escape_count = 0
    escapes = []
    pads, groups, nets, plated = [], {}, {}, {}
    for fp in board.GetFootprints():
        if fp.GetLayer() != p.F_Cu or len(fp.Zones()):
            raise ValueError("Expected front-mounted parts without footprint zones")
        amp = (
            fp.GetValue() == "MAX98357A"
            and str(fp.GetFPID().GetLibItemName()) == "TQFN-16-1EP_3x3mm_P0.5mm_EP1.23x1.23mm"
        )
        ref = fp.GetReference()
        routed_balls = {}
        if ref in bga:
            routed_balls = fanout(
                board, p, fp, bga.pop(ref), widths, ox, oy, layers, sites, escapes
            )
            fanouts[ref] = routed_balls
            escape_count += len(routed_balls)
        if amp:
            n, extra = amplifier_escape(fp, p, board, ox, oy, groups, nets)
            escape_count += n
            escapes.extend(extra)
        for pad in fp.Pads():
            name = pad.GetNetname()
            box = pad.GetBoundingBox()
            x, y = p.ToMM(box.GetCenter())
            x, y = (x - ox) / STEP, (y - oy) / STEP
            rx, ry = p.ToMM(box.GetWidth()) / STEP / 2, p.ToMM(box.GetHeight()) / STEP / 2
            if max(rx, ry) > 205 or len(pads) >= 80:
                raise ValueError("Oversize pad or more than 80 pads")
            sides = [z for z, layer in enumerate(layers) if pad.GetLayerSet().Contains(layer)]
            if pad.GetAttribute() == p.PAD_ATTRIB_NPTH:
                sides = list(range(len(layers)))
            pads.append((name, x, y, rx, ry, sides))
            if name and not amp:
                # A custom pad's bounding center may be an aperture. Route to its copper anchor.
                if pad.GetShape() == p.PAD_SHAPE_CUSTOM:
                    ax, ay = p.ToMM(pad.GetPosition())
                    x, y = (ax - ox) / STEP, (ay - oy) / STEP
                if pad.GetNumber() in routed_balls:
                    escaped_nets.add(name)
                    u, v = routed_balls[pad.GetNumber()]
                    xy = (round((u - ox) / STEP), round((v - oy) / STEP))
                    groups.setdefault(name, []).append((*xy, len(layers) - 1))
                    plated.setdefault(name, set()).add(xy)
                else:
                    groups.setdefault(name, []).append((round(x), round(y), 0))
                if pad.GetAttribute() == p.PAD_ATTRIB_PTH and len(sides) == len(layers):
                    plated.setdefault(name, set()).add((round(x), round(y)))
                nets[name] = pad.GetNet()
    if bga:
        raise ValueError("Unknown BGA reference")
    pads.extend(escapes)
    if ground and ground not in groups:
        raise ValueError(f"Ground net {ground!r} not found. Available: {sorted(groups)}")
    if not groups:
        raise ValueError("No assigned nets")
    penalty = {"balanced": 4, "compact": 2, "coverage": 8}[strategy] if ground else 0
    priority = {name: i for i, name in enumerate(json.loads(priority_json))}
    for name in priority:
        if name == ground or len(groups.get(name, [])) < 2:
            raise ValueError(f"Expected a routable priority net other than ground: {name!r}")
    for name in widths:
        if len(groups.get(name, [])) < 2:
            raise ValueError(f"Width override requires a net with at least two pads: {name!r}")
    pair = json.loads(pair_json)
    pair_stats = None
    if pair:
        names = pair["nets"]
        if escaped_nets.intersection(names):
            raise ValueError("The front-layer pair cannot include a BGA escape via")
        if ground in names or any(len(groups.get(n, [])) != 2 for n in names):
            raise ValueError("Select two independent two-pad signal nets")
        widths_pair = {widths.get(n, WIDTH) for n in names}
        if len(widths_pair) != 1:
            raise ValueError("Use equal pair widths")
        count_pair, pair_stats = route_pair(
            board,
            p,
            names,
            widths_pair.pop(),
            pair["gap"],
            pair["tune"],
            ox,
            oy,
            pads,
            groups,
            pair.get("offset", 0),
        )
        escape_count += count_pair
    pad_keepout = set()
    for _, x, y, rx, ry, _ in pads:
        halo = (VIA / 2 + CLEARANCE) / STEP + 0.5
        grow(pad_keepout, x, y, rx + halo, ry + halo)

    def plan(name, fixed):
        # Keep each net's obstacles separate so a retry can remove just one net.
        width = widths.get(name, WIDTH)
        blocked = [set() for _ in layers]
        no_via = pad_keepout.copy()
        for _, copper, drills in fixed.values():
            for z in range(len(layers)):
                blocked[z].update(copper[width][z])
            no_via.update(drills)
        occupied = {w: [set() for _ in layers] for w in {WIDTH, *widths.values()}}
        drills = set()
        paths = []
        remaining = sorted(groups[name])
        for other, x, y, rx, ry, sides in pads:
            if other != name:
                halo = (width / 2 + CLEARANCE) / STEP + 0.5
                for side in sides:
                    grow(blocked[side], x, y, rx + halo, ry + halo)
        tree = {remaining.pop(0)}
        barrels = plated.get(name, set())
        while remaining:
            _, start, end = min((math.dist(a, b), a, b) for a in tree for b in remaining)
            try:
                path = search(start, end, limits, blocked, no_via, barrels, penalty)
            except ValueError as exc:
                raise RoutingError(name, start, end, f"{start} to {end}: {exc}") from exc
            remaining.remove(end)
            tree.update(path)
            paths.append(path)
            for x, y, z in path:
                for future, layers_used in occupied.items():
                    gap = ((width + future) / 2 + CLEARANCE) / STEP + 0.5
                    grow(layers_used[z], x, y, gap, gap)
                radius = (width / 2 + VIA / 2 + CLEARANCE) / STEP + 0.5
                grow(drills, x, y, radius, radius)
            for a, b in zip(path, path[1:], strict=False):
                if a[2] == b[2] or a[:2] in barrels:
                    continue
                for future, layers_used in occupied.items():
                    gap = ((VIA + future) / 2 + CLEARANCE) / STEP + 0.5
                    for cells in layers_used:
                        grow(cells, a[0], a[1], gap, gap)
                gap = (VIA + CLEARANCE) / STEP + 0.5
                grow(drills, a[0], a[1], gap, gap)
            no_via.update(drills)
        return paths, occupied, drills

    order = sorted(
        groups,
        key=lambda n: (
            n == ground,
            priority.get(n, len(priority)),
            -widths.get(n, WIDTH),
            len(groups[n]),
            n,
        ),
    )
    plans, repairs = plan_with_retries([n for n in order if len(groups[n]) >= 2], priority, plan)
    tracks, vias = escape_count, len(sites)
    transitions = []
    returns = set(plated.get(ground, set()))
    for name, (paths, _, _) in plans.items():
        width = widths.get(name, WIDTH)
        barrels = plated.get(name, set())
        for path in paths:
            bends = corners(path)
            for a, b in zip(bends, bends[1:], strict=False):
                if a == b:
                    continue
                if a[2] != b[2]:
                    if a[:2] in barrels:
                        continue
                    item = p.PCB_VIA(board)
                    item.SetPosition(pos(a))
                    item.SetLayerPair(p.F_Cu, p.B_Cu)
                    item.SetWidth(p.FromMM(VIA))
                    item.SetDrill(p.FromMM(DRILL))
                    vias += 1
                    if name == ground:
                        returns.add(a[:2])
                    else:
                        transitions.append((name, a[:2]))
                else:
                    item = p.PCB_TRACK(board)
                    item.SetLayer(layers[a[2]])
                    item.SetStart(pos(a))
                    item.SetEnd(pos(b))
                    item.SetWidth(p.FromMM(width))
                    tracks += 1
                item.SetNet(nets[name])
                board.Add(item)
    if ground:
        for layer in stack:
            zone = p.ZONE(board)
            zone.SetNet(nets[ground])
            zone.SetLayer(layer)
            zone.SetLocalClearance(p.FromMM(CLEARANCE))
            zone.SetPadConnection(p.ZONE_CONNECTION_FULL)
            polygon = p.VECTOR_VECTOR2I()
            for x, y in [(left, top), (right, top), (right, bottom), (left, bottom)]:
                polygon.append(p.VECTOR2I_MM(x, y))
            zone.AddPolygon(polygon)
            board.Add(zone)
    stitches = []
    if ground and int(stitch_limit) and transitions:
        filler = p.ZONE_FILLER(board)
        filler.Fill(board.Zones())
        keepout = pad_keepout.copy()
        for _, _, drills in plans.values():
            keepout.update(drills)
        zones = {z.GetLayer(): z for z in board.Zones()}

        def filled(xy):
            return all(zones[layer].HitTestFilledArea(layer, pos(xy)) for layer in stack)

        for name, signal in sorted(
            transitions, key=lambda t: (priority.get(t[0], len(priority)), t)
        ):
            if len(stitches) >= int(stitch_limit):
                break
            xy = stitch_site(signal, returns, keepout, limits, filled)
            if xy is None:
                continue
            via = p.PCB_VIA(board)
            via.SetPosition(pos(xy))
            via.SetLayerPair(p.F_Cu, p.B_Cu)
            via.SetWidth(p.FromMM(VIA))
            via.SetDrill(p.FromMM(DRILL))
            via.SetNet(nets[ground])
            board.Add(via)
            returns.add(xy)
            stitches.append(
                {
                    "net": name,
                    "signal_mm": list(p.ToMM(pos(signal))),
                    "ground_mm": list(p.ToMM(pos(xy))),
                }
            )
            vias += 1
    if not p.SaveBoard(target, board):
        raise OSError("Cannot save routed board")
    if original != count:
        pcb = Path(target)
        pcb.write_text(expand_stackup(pcb.read_text(encoding="utf8"), count), encoding="utf8")
    Path(target).with_suffix(".routing.json").write_text(
        json.dumps(
            {
                "bga_sites_mm": fanouts,
                "pair": pair_stats,
                "copper_layers": count,
                "ground_planes": [board.GetLayerName(layer) for layer in planes],
                "tracks_per_layer": {
                    board.GetLayerName(layer): sum(
                        not isinstance(t, p.PCB_VIA) and t.GetLayer() == layer
                        for t in board.GetTracks()
                    )
                    for layer in stack
                },
                "capacitor_distances": distances,
                "repairs": repairs,
                "stitches": stitches,
                "tracks": tracks,
                "vias": vias,
                "ground": ground,
                "net_widths_mm": widths,
                "strategy": strategy,
                "priority_nets": list(priority),
            }
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    route(*sys.argv[1:])

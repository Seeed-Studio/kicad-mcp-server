import json
import sys
from pathlib import Path

import pcbnew as p


def finish(text):
    """Use the XIAO black mask, white legends and ENIG finish on both sides."""
    for side in ("Top", "Bottom"):
        for kind, color in (("Solder Mask", "Black"), ("Silk Screen", "White")):
            token = f'(type "{side} {kind}")'
            if text.count(token) != 1:
                raise ValueError(f"Missing stackup item {token}")
            text = text.replace(token, token + f'\n\t\t\t\t(color "{color}")')
    return text.replace('(copper_finish "None")', '(copper_finish "ENIG")')


def replay(folder, route):
    target = folder / "XIAO_N6.kicad_pcb"
    b = p.LoadBoard(str(target))
    nets = {pad.GetNetname(): pad.GetNet() for pad in b.GetPads()}
    layers = [p.F_Cu, p.In2_Cu, p.In3_Cu, p.B_Cu]

    def pos(x, y):
        return p.VECTOR2I_MM(99.99 + x * 0.05, 79.98 + y * 0.05)

    for line in route.read_text().splitlines():
        n, *coords = line.split()
        x, y, z, u, v, w = map(int, coords[:6])
        if z == w:
            obj = p.PCB_TRACK(b)
            obj.SetStart(pos(x, y))
            obj.SetEnd(pos(u, v))
            obj.SetWidth(p.FromMM(float(coords[6])))
            obj.SetLayer(layers[z])
        else:
            lo, hi = sorted([z, w])
            obj = p.PCB_VIA(b)
            obj.SetViaType(
                p.VIATYPE_THROUGH
                if (lo, hi) == (0, 3)
                else p.VIATYPE_BURIED
                if lo == 1 and hi == 2
                else p.VIATYPE_BLIND
            )
            obj.SetLayerPair(layers[lo], layers[hi])
            obj.SetPosition(pos(x, y))
            obj.SetWidth(p.FromMM(0.25))
            obj.SetDrill(p.FromMM(0.1))
        obj.SetNet(nets[n])
        b.Add(obj)
    for layer in [p.In1_Cu, p.In4_Cu, p.F_Cu, p.B_Cu, p.In2_Cu, p.In3_Cu]:
        z = p.ZONE(b)
        z.SetLayer(layer)
        z.SetNet(nets[{p.In2_Cu: "/CORE", p.In3_Cu: "/AUX18"}.get(layer, "/GND")])
        z.SetLocalClearance(p.FromMM(0.1))
        z.SetMinThickness(p.FromMM(0.1))
        z.SetPadConnection(p.ZONE_CONNECTION_FULL)
        poly = p.VECTOR_VECTOR2I()
        for x, y in [(0, 0), (17.78, 0), (17.78, 21), (0, 21)]:
            poly.append(p.VECTOR2I_MM(100 + x, 80 + y))
        z.AddPolygon(poly)
        b.Add(z)
    b.GetDesignSettings().m_HasStackup = True
    if not p.SaveBoard(str(target), b):
        raise OSError(target)
    target.write_text(finish(target.read_text(encoding="utf-8")), encoding="utf-8")
    pro = target.with_suffix(".kicad_pro")
    s = json.loads(pro.read_text())
    s["board"]["design_settings"]["rules"].update(
        min_clearance=0.075,
        min_track_width=0.08,
        min_hole_clearance=0.1,
        min_hole_to_hole=0.15,
        min_through_hole_diameter=0.1,
        min_via_annular_width=0.075,
        min_via_diameter=0.25,
    )
    s["net_settings"]["classes"][0].update(
        clearance=0.075, track_width=0.08, via_diameter=0.25, via_drill=0.1, microvia_diameter=0.25
    )
    pro.write_text(json.dumps(s, indent=2))


if __name__ == "__main__":
    replay(Path(sys.argv[1]), Path(sys.argv[2]))

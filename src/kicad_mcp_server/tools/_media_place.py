"""Fit the carrier socket and label each cable contact."""

import json
import sys
from pathlib import Path

import pcbnew as p
from _place_board import refine_capacitors


def build(path, config):
    b = p.LoadBoard(path)
    info = json.loads(Path(config).read_text())

    def xy(x, y):
        return p.VECTOR2I_MM(100 + x, 80 + y)

    def legend(text, x, y, size=0.9):
        t = p.PCB_TEXT(b)
        t.SetText(text)
        t.SetLayer(p.F_SilkS)
        t.SetTextSize(p.VECTOR2I_MM(size, size))
        t.SetTextThickness(p.FromMM(0.15))
        t.SetPosition(xy(x, y))
        b.Add(t)

    for f in b.GetFootprints():
        ref = f.GetReference()
        x, y = info["positions"][ref]
        f.SetPosition(xy(x, y))
        if ref.startswith("J"):
            f.Reference().SetVisible(False)
            name, signals, _, _ = info["ports"][ref]
            if ref not in ("J1", "J2"):
                legend(name, x + 2 if x < 30 else x - 2, y - 2.8, 1.05)
                for i, n in enumerate(signals.split()):
                    legend(n, x + 5 if x < 30 else x - 5, y + i * 2.54)
    legend("USB", 30, 2)
    legend("XIAO", 30, 10, 1.7)
    legend("ESP32-S3", 30, 13)
    legend("MEDIA   /   B" if info.get("onboard_mic") else "MEDIA   /   01", 30, 30, 1.7)
    legend("I2S    +    SPI    +    I2C", 30, 34)
    distances = refine_capacitors(
        p, b, 60, 42, info.get("capacitor_targets", {}), "/GND", reserved=[(20, 0, 20, 22)]
    )
    for fp in b.GetFootprints():
        if fp.GetReference() in distances:
            x, y = p.ToMM(fp.GetPosition())
            info["positions"][fp.GetReference()] = [round(x - 100, 6), round(y - 80, 6)]
    Path(config).write_text(json.dumps(info, indent=2), encoding="utf-8")
    b.GetDesignSettings().m_HasStackup = True
    for fp in b.GetFootprints():
        if fp.GetReference() in ("J1", "J2"):
            x = 22.38 if fp.GetReference() == "J1" else 37.62
            for pad in fp.Pads():
                expected = xy(x, 3.4 + (int(pad.GetNumber()) - 1) * 2.54)
                if (pad.GetPosition() - expected).EuclideanNorm() > 10:
                    raise ValueError("Socket pad does not align with XIAO")
    if not p.SaveBoard(path, b):
        raise OSError(path)
    place = Path(path).with_suffix(".placement.json")
    data = json.loads(place.read_text())
    data["positions_mm"] = info["positions"]
    data["capacitor_distances"] = distances
    place.write_text(json.dumps(data, indent=2))


if __name__ == "__main__":
    build(*sys.argv[1:])

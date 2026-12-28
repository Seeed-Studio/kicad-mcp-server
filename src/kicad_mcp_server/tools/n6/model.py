"""Simplified mechanical envelope. VRML units in KiCad are 2.54 mm."""

from .design import BALLS
from .sheet import ROWS


def package_model(folder):
    lines = ["#VRML V2.0 utf8"]

    def block(x, y, z, w, h, d, color):
        lines.append(f"""Transform {{ translation {x / 2.54} {y / 2.54} {z / 2.54} children [
        Shape {{ appearance Appearance {{ material Material {{ diffuseColor {color} }} }}
        geometry Box {{ size {w / 2.54} {h / 2.54} {d / 2.54} }} }} ] }}""")

    block(0, 0, 0.295, 8, 8, 0.19, "0.08 0.13 0.11")
    block(0, 0, 0.69, 7.95, 7.95, 0.6, "0.12 0.13 0.14")
    block(-3.4, 3.4, 1, 0.27, 0.27, 0.025, "0.66 0.69 0.68")
    for k in BALLS:
        x = (int(k[1:]) - 8) * 0.5
        y = (7 - ROWS.index(k[0])) * 0.5
        lines.append(f"""Transform {{ translation {x / 2.54} {y / 2.54} 0.043 children [
          Shape {{ appearance Appearance {{ material Material {{ diffuseColor 0.6 0.6 0.6 }} }}
          geometry Sphere {{ radius 0.052 }} }} ] }}""")
    # Illustrative package legend for render orientation, not a vendor marking.
    font = {
        "N": ["10001", "11001", "10101", "10011", "10001"],
        "6": ["11111", "10000", "11111", "10001", "11111"],
    }
    for i, letter in enumerate("N6"):
        for j, row in enumerate(font[letter]):
            for k, bit in enumerate(row):
                if bit == "1":
                    block(
                        (i * 7 + k - 5.5) * 0.24,
                        (2 - j) * 0.24,
                        0.996,
                        0.241,
                        0.241,
                        0.008,
                        "0.62 0.65 0.62",
                    )
    (folder / "N6.wrl").write_text("\n".join(lines), encoding="ascii")

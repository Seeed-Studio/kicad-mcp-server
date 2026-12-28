"""Project-local KiCad libraries and annotated sheet for the N6 prototype."""

from uuid import uuid4

from ...parsers.sexpr import quote
from .design import BALLS, EDGES

ROWS = "ABCDEFGHJKLMNPR"
FONT = "(effects (font (size 1.1 1.1)))"


def library(folder):
    pretty = folder / "N6.pretty"
    pretty.mkdir(exist_ok=True)
    for kind, ext in [("fp", "pretty"), ("sym", "kicad_sym")]:
        (folder / f"{kind}-lib-table").write_text(
            f'({kind}_lib_table (version 7) (lib (name "N6")(type "KiCad")(uri "${{KIPRJMOD}}/N6.{ext}")(options "")(descr "N6 engineering sample")))',
            encoding="utf-8",
        )

    def footprint(name, geometry):
        (pretty / f"{name}.kicad_mod").write_text(
            f'''(footprint "{name}" (version 20260206)
        (generator "pcbnew") (layer "F.Cu")
        (property "Reference" "REF**" (at 0 -2) (layer "F.SilkS") {FONT})
        (property "Value" "{name}" (at 0 2) (layer "F.Fab") {FONT})
        {geometry})''',
            encoding="utf-8",
        )

    bga = [
        '(fp_rect (start -4 -4)(end 4 4)(stroke(width 0.1)(type solid))(fill no)(layer "F.Fab"))',
        '(fp_rect (start -4.15 -4.15)(end 4.15 4.15)(stroke(width 0.05)(type solid))(fill no)(layer "F.CrtYd"))',
        '(fp_circle(center -3.95 -3.95)(end -3.83 -3.95)(stroke(width 0.1)(type solid))(fill solid)(layer "F.SilkS"))',
    ]
    for k in BALLS:
        x = (int(k[1:]) - 8) * 0.5
        y = (ROWS.index(k[0]) - 7) * 0.5
        bga.append(
            f'(pad "{k}" smd circle (at {x} {y})(size 0.25 0.25)(layers "F.Cu" "F.Paste" "F.Mask"))'
        )
    bga.append(
        '(model "${KIPRJMOD}/N6.wrl" (offset(xyz 0 0 0))(scale(xyz 1 1 1))(rotate(xyz 0 0 0)))'
    )
    footprint("VFBGA142", " ".join(bga))
    edge = []
    for i in range(len(EDGES)):
        x = -7.62 if i < 7 else 7.62
        y = (i - 3 if i < 7 else 10 - i) * 2.54
        edge.append(
            f'(pad "{i + 1}" thru_hole {"rect" if i == 0 else "circle"} (at {x} {y})(size 1.5 1.5)(drill 0.9)(layers "*.Cu" "*.Mask"))'
        )
        cx = -8.89 if x < 0 else 8.89
        edge.append(
            f'(pad "{i + 1}" thru_hole circle (at {cx} {y})(size 1.48 1.48)(drill 0.88)(property pad_prop_castellated)(layers "*.Cu" "*.Mask"))'
        )
    footprint("XIAO14", " ".join(edge))
    footprint("Debug", '(pad "1" smd circle(at 0 0)(size 1.3 1.3)(layers "F.Cu" "F.Mask"))')
    footprint("Probe", '(pad "1" smd circle(at 0 0)(size 0.85 0.85)(layers "F.Cu" "F.Mask"))')


def field(name, value, x, y, hidden=False):
    return f'(property "{name}" {quote(value)} (at {x:.3f} {y:.3f} 0) (effects(font(size 1.15 1.15)) {"(hide yes)" if hidden else ""}))'


def symbol(ref, part):
    count = len(part["pins"])
    half = (count + 1) // 2
    width = 25.4 if ref == "U1" else 11.43
    height = (half // 2 + 1) * 2.54
    geometry = [
        f"(rectangle(start {-width} {height})(end {width} {-height})(stroke(width 0)(type default))(fill(type background)))"
    ]
    endpoints = {}
    pins = list(part["pins"].items())
    if ref == "U1":
        pins.sort(key=lambda row: (row[1][1] == "-", row[1][1], row[1][0]))
    for i, (num, (name, net)) in enumerate(pins):
        side = -1 if i < half else 1
        x = side * (width + 2.54)
        y = ((half - 1) // 2 - i % half) * 2.54
        kind = "passive"
        if ref == "U1":
            if name.startswith("P") and name[1:2] in "ABCDEFGHJN" and name != "PDR_ON":
                kind = "bidirectional"
            if name.startswith(("VDD", "VSS", "VREF", "VBAT")):
                kind = "power_in"
            if name in ("PWR_ON", "V08CAP") or num == "H1":
                kind = "power_out"
        if ref in ("U3", "U4", "U5") and name == "OUT":
            kind = "power_out"
        if ref in ("L1", "L2") and num == "2":
            kind = "power_out"

        if ref == "J1" and net in ("GND", "5V"):
            kind = "power_out"
        geometry.append(
            f"(pin {kind} line (at {x} {y} {0 if side < 0 else 180})(length 2.54)(name {quote(name)} {FONT})(number {quote(num)} {FONT}))"
        )
        endpoints[num] = (x, -y, side)
    if ref[0] in "RCL" or ref.startswith("TP"):
        geometry = []
        height = 3.81

        def line(x, y, u, v):
            geometry.append(
                f"(polyline(pts(xy {x} {y})(xy {u} {v}))(stroke(width 0.25)(type default))(fill(type none)))"
            )

        if ref.startswith("TP"):
            geometry.append(
                "(circle(center 0 0)(radius 0.8)(stroke(width 0.25)(type default))(fill(type none)))"
            )
            endpoints = {"1": (-3.81, 0, -1)}
            length = 3.01
        elif ref[0] == "C":
            for h in (-0.508, 0.508):
                line(-1.9, h, 1.9, h)
            endpoints = {"1": (0, -3.81, 0), "2": (0, 3.81, 0)}
            length = 3.302
        else:
            endpoints = {"1": (-5.08, 0, -1), "2": (5.08, 0, 1)}
            length = 2.54
            if ref[0] == "R":
                geometry.append(
                    "(rectangle(start -2.54 1.016)(end 2.54 -1.016)(stroke(width 0.25)(type default))(fill(type none)))"
                )
            else:
                for j in range(4):
                    x = -2.54 + 1.27 * j
                    geometry.append(
                        f"(arc(start {x} 0)(mid {x + 0.635} .635)(end {x + 1.27} 0)(stroke(width 0.2)(type default))(fill(type none)))"
                    )
        for num, (px, py, side) in endpoints.items():
            angle = 0 if side < 0 else 180 if side else 270 if py < 0 else 90
            pin_type = "power_out" if ref[0] == "L" and num == "2" else "passive"
            geometry.append(
                f'(pin {pin_type} line(at {px} {-py} {angle})(length {length})(name "~" {FONT})(number "{num}" {FONT}))'
            )
    ident = "Part_" + ref
    block = f'''(symbol "{ident}" (pin_names(offset 0.65))(in_bom yes)(on_board yes)
    {field("Reference", ref.rstrip("0123456789"), 0, height + 1.27)}
    {field("Value", part["value"], 0, -height - 1.27)}
    {field("Footprint", part["fp"], 0, 0, True)}
    (symbol "{ident}_1_1" {" ".join(geometry)}))'''
    if ref[0] in "RCL" or ref.startswith("TP"):
        block = block.replace(
            "(pin_names(offset 0.65))", "(pin_numbers(hide yes))(pin_names(hide yes))"
        )
    return block, endpoints, height


def schematic(folder, parts):
    root = uuid4()
    library(folder)
    definitions = []
    embedded = []
    items = []
    positions = {
        "U1": (66, 144),
        "J1": (64, 281),
        "J2": (165, 66),
        "U2": (316, 66),
        "Y1": (468, 65),
        "U3": (165, 143),
        "U4": (225, 143),
        "U5": (165, 177),
        "U6": (317, 143),
        "L1": (482, 143),
        "L2": (380, 143),
        "C38": (542, 145),
        "C39": (537, 254),
        "C40": (537, 176),
        "C41": (515, 66),
        "C42": (548, 66),
        "C43": (391, 178),
    }
    positions.update(
        {
            f"R{i}": xy
            for i, xy in enumerate(
                [
                    (223, 53),
                    (223, 74),
                    (165, 95),
                    (487, 250),
                    (487, 272),
                    (380, 51),
                    (380, 71),
                    (380, 91),
                    (309, 178),
                    (350, 178),
                    (225, 177),
                    (479, 176),
                ],
                1,
            )
        }
    )
    positions.update(
        {
            f"TP{i}": xy
            for i, xy in enumerate(
                [
                    (211, 240),
                    (159, 240),
                    (211, 266),
                    (318, 240),
                    (370, 240),
                    (318, 266),
                    (159, 266),
                ],
                1,
            )
        }
    )

    def title(x, y, text, size=2):
        items.append(
            f'(text {quote(text)} (exclude_from_sim no)(at {x} {y} 0)(effects(font(size {size} {size})(bold yes))(justify left bottom))(uuid "{uuid4()}"))'
        )

    def panel(x, y, w, h, text):
        items.append(
            f'(rectangle(start {x} {y})(end {x + w} {y + h})(stroke(width 0.25)(type default)(color 52 94 120 1))(fill(type none))(uuid "{uuid4()}"))'
        )
        title(x + 5, y + 9, text, 2.35)

    title(19, 23, "XIAO   /   STM32N657Z0     •     HARDWARE DESIGN     /     REV B", 3.6)
    title(425, 22, "ENGINEERING SAMPLE    |    6 LAYERS    |    USB-C UP", 1.9)
    panel(18, 31, 96, 219, "01   MCU   /   VFBGA142")
    panel(18, 255, 96, 112, "02   XIAO   /   14 PIN")
    for j, row in enumerate(
        [
            "D0 - D3      ADC inputs",
            "D4 / D5      I2C2   SDA / SCL",
            "D6 / D7      USART1   TX / RX",
            "D8 - D10    SPI3   SCK / MISO / MOSI",
            "VREF+         1.8 V analog domain",
        ]
    ):
        title(27, 312 + j * 10, row, 1.6)
    for j, label in enumerate(
        [
            "03   USB-C   /   DEVICE",
            "04   QSPI   /   BOOT FLASH",
            "05   HSE   /   48 MHz",
            "06   MAIN   /   ALWAYS ON",
            "07   SWITCHED 1.8 V   /   BUCK",
            "08   CORE   /   SMPS",
            "09   SWD   /   C5 PADS 23 - 26",
            "10   BOOT   /   TEST",
            "11   STRAPS   /   RESET",
        ]
    ):
        panel(121 + 152 * (j % 3), 31 + 88 * (j // 3), 147, 82, label)
    title(140, 284, "USB up, back view     CLK   IO    /    GND   RST", 1.55)
    title(288, 284, "BOOT0 and BOOT1 default low", 1.55)
    title(137, 198, "PWR_ON enables USB33 and AUX18", 1.55)
    title(436, 108, "Check crystal loading against PCB parasitics", 1.45)

    def wire(x, y, u, v):
        items.append(f'(wire(pts(xy {x:.4f} {y:.4f})(xy {u:.4f} {v:.4f}))(uuid "{uuid4()}"))')

    def label(net, x, y):
        items.append(
            f'(label "{net}"(at {x:.4f} {y:.4f} 180)(effects(font(size 1.1 1.1))(justify right bottom))(uuid "{uuid4()}"))'
        )

    for first, last, x, y in [
        (1, 4, 148, 319),
        (5, 13, 261, 319),
        (14, 16, 481, 319),
        (17, 17, 549, 319),
        (18, 28, 148, 359),
        (29, 37, 389, 359),
    ]:
        rail = parts[f"C{first}"]["pins"]["1"][1]
        left = round(x / 1.27) * 1.27
        cy = round(y / 1.27) * 1.27
        title(x - 18, y - 16, rail + "    /    BYPASS", 1.8)
        for i in range(first, last + 1):
            cx = left + 19.05 * (i - first)
            positions[f"C{i}"] = (cx, cy)
            for sign, net in [(-1, rail), (1, "GND")]:
                ry = cy + sign * 7.62
                wire(cx, cy + sign * 3.81, cx, ry)
                if i == first:
                    label(net, cx - 6.35, ry)
                    wire(cx - 6.35, ry, cx, ry)
                if i < last:
                    wire(cx, ry, cx + 19.05, ry)
                    items.append(
                        f'(junction(at {cx:.4f} {ry:.4f})(diameter 0)(color 0 0 0 0)(uuid "{uuid4()}"))'
                    )
    title(
        20,
        389,
        "Verify power sequencing, flash configuration, impedance and assembly clearances before fabrication.",
        1.7,
    )
    for ref, part in parts.items():
        x, y = [round(c / 1.27) * 1.27 for c in positions[ref]]
        block, endpoints, height = symbol(ref, part)
        definitions.append(block)
        embedded.append(block.replace('(symbol "Part_', '(symbol "N6:Part_', 1))
        pins = []
        for num, (dx, dy, side) in endpoints.items():
            net = part["pins"][num][1]
            pins.append(f'(pin "{num}" (uuid "{uuid4()}"))')
            a, b = x + dx, y + dy
            if net == "-":
                items.append(f'(no_connect(at {a:.4f} {b:.4f})(uuid "{uuid4()}"))')
                continue
            if side == 0:
                if int(ref[1:]) > 37:
                    ey = y + (-7.62 if dy < 0 else 7.62)
                    wire(a, b, a, ey)
                    wire(a, ey, a - 5.08, ey)
                    label(net, a - 5.08, ey)
                continue
            end = a + side * 2.54
            items.append(f'(wire(pts(xy {a:.4f} {b:.4f})(xy {end:.4f} {b:.4f}))(uuid "{uuid4()}"))')
            items.append(
                f'(label "{net}" (at {end:.4f} {b:.4f} {180 if side < 0 else 0})(effects(font(size 1 1))(justify {"right" if side < 0 else "left"} bottom))(uuid "{uuid4()}"))'
            )
        items.append(f'''(symbol(lib_id "N6:Part_{ref}")(at {x} {y} 0)(unit 1)(in_bom yes)(on_board yes)(uuid "{uuid4()}")
        {field("Reference", ref, x + 5.08 if ref[0] == "C" else x, y - 1.27 if ref[0] == "C" else y - height - 1.6)}
        {field("Value", part["value"], x + 5.08 if ref[0] == "C" else x, y + 1.27 if ref[0] == "C" else y + height + 1.6)}
        {field("Footprint", part["fp"], x, y, True)}
        {" ".join(pins)}
        (instances(project "XIAO_N6"(path "/{root}"(reference "{ref}")(unit 1)))))''')
    (folder / "N6.kicad_sym").write_text(
        f'(kicad_symbol_lib(version 20251024)(generator "kicad_symbol_editor") {" ".join(definitions)})',
        encoding="utf-8",
    )
    sheet = folder / "XIAO_N6.kicad_sch"
    sheet.write_text(
        f'''(kicad_sch(version 20260101)(generator "eeschema")(uuid "{root}")(paper "A2")
    (title_block(title "XIAO N6 | Design study")(rev "B")(company "Engineering prototype"))
    (lib_symbols {" ".join(embedded)}) {" ".join(items)}
    (sheet_instances(path "/"(page "1"))))''',
        encoding="utf-8",
    )
    return sheet

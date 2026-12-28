"""N6 board definition. Ball names and muxes derived from ST open pin data."""

import json
from pathlib import Path

BALLS = json.loads(Path(__file__).with_name("balls.json").read_text(encoding="utf-8"))
IO = [
    ("D0", "R14", "ADC1_INP0"),
    ("D1", "P14", "ADC1_INP1"),
    ("D2", "P12", "ADC1_INP14"),
    ("D3", "N2", "ADC1_INP2"),
    ("D4", "N14", "I2C2_SDA"),
    ("D5", "N15", "I2C2_SCL"),
    ("D6", "P11", "USART1_TX"),
    ("D7", "R11", "USART1_RX"),
    ("D8", "A9", "SPI3_SCK"),
    ("D9", "B9", "SPI3_MISO"),
    ("D10", "A10", "SPI3_MOSI"),
]
# PA6 is BOOT1, so D3 uses PF11 instead.

EDGES = [x[0] for x in IO] + ["3V3", "GND", "5V"]
POWER = {
    "VSS": "GND",
    "VSSAPMU": "GND",
    "VSSAON": "GND",
    "VSSA": "GND",
    "VSSSMPS": "GND",
    "PDR_ON": "3V3",
    "VDD": "3V3",
    "VBAT": "3V3",
    "VDDIO3": "3V3",
    "VDDIO4": "3V3",
    "VDDA18AON": "AON18",
    "VDDA18PLL": "AON18",
    "VDDA18USB": "AUX18",
    "VDDA18PMU": "AUX18",
    "VDDSMPS": "AUX18",
    "VDDA18ADC": "AUX18",
    "VREF+": "AUX18",
    "VREF-": "GND",
    "VDDCSI": "GND",
    "VDDA18CSI": "GND",
    "VDDCORE": "CORE",
    "VFBSMPS": "CORE",
    "VLXSMPS": "LX",
    "V08CAP": "V08CAP",
    "VDD33USB": "USB33",
    "PWR_ON": "PWR_ON",
    "NRST": "NRST",
    "BOOT0": "BOOT0",
    "OTG1_HSDM": "USB_DM",
    "OTG1_HSDP": "USB_DP",
    "OTG1_TXRTUNE": "TUNE",
    "OTG2_HSDM": "GND",
    "OTG2_HSDP": "GND",
}
FLASH = {"PN1": "NCS1", "PN2": "IO0", "PN3": "IO1", "PN4": "IO2", "PN5": "IO3", "PN6": "CLK"}
USB = "Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal"
NOR = "Package_SON:WSON-8-1EP_6x5mm_P1.27mm_EP3.4x4.3mm"
LDO = "Package_TO_SOT_SMD:SOT-23-5"
BUCK = "Package_TO_SOT_SMD:SOT-23-6"


def design():
    parts = {}

    def add(ref, value, fp, names, nets, xy=None, angle=0, back=False):
        if isinstance(names, str):
            names = dict(enumerate(names.split(), 1))
        if isinstance(nets, str):
            nets = nets.split()
        if isinstance(nets, list):
            nets = dict(zip(names, nets, strict=True))
        assert names.keys() == nets.keys() and ref not in parts
        parts[ref] = {
            "value": value,
            "fp": fp,
            "pins": {str(k): [v, nets[k]] for k, v in names.items()},
            "xy": xy,
            "angle": angle,
            "back": back,
        }

    mapping = {k: POWER.get(v["name"], "-") for k, v in BALLS.items()}
    mapping.update({"R8": "SWCLK", "R9": "SWDIO", "P13": "BOOT1", "A7": "HSE_IN", "B7": "HSE_OUT"})
    for d, ball, signal in IO:
        if signal not in BALLS[ball]["signals"] or mapping[ball] != "-":
            raise ValueError(f"Invalid or reserved mux {ball}: {signal}")
        mapping[ball] = d
    for k, info in BALLS.items():
        if info["name"] in FLASH:
            signal = FLASH[info["name"]]
            assert "XSPIM_P2_" + signal in info["signals"]
            mapping[k] = "QS_" + signal
    add(
        "U1",
        "STM32N657Z0H3Q",
        "N6:VFBGA142",
        {k: v["name"].split("(")[0] for k, v in BALLS.items()},
        mapping,
        (8.89, 12.68),
    )
    add("J1", "XIAO 14", "N6:XIAO14", dict(enumerate(EDGES, 1)), EDGES, (8.89, 10.5))
    usb = {
        s + str(i): n
        for s in "AB"
        for i, n in [
            (1, "GND"),
            (4, "5V"),
            (5, "CC1" if s == "A" else "CC2"),
            (6, "USB_DP"),
            (7, "USB_DM"),
            (8, "-"),
            (9, "5V"),
            (12, "GND"),
        ]
    }
    usb["SH"] = "GND"
    add(
        "J2",
        "USB4105",
        USB,
        {k: (v if v != "-" else "SBU") for k, v in usb.items()},
        usb,
        (8.89, 2.275),
        180,
    )
    add(
        "U2",
        "W25Q128JV-E",
        NOR,
        "CS IO1 IO2 GND IO0 CLK IO3 VCC EP",
        "QS_NCS1 QS_IO1 QS_IO2 GND QS_IO0 QS_CLK QS_IO3 3V3 GND",
        (11.1, 12),
        0,
        True,
    )
    for ref, part, ports, xy in [
        ("U3", "TLV75533P", "5V GND 5V - 3V3", (4.65, 18.95)),
        ("U4", "TLV75518P", "3V3 GND 3V3 - AON18", (9, 18.95)),
        ("U5", "TLV75533P", "5V GND PWR_ON - USB33", (13.25, 18.95)),
    ]:
        add(ref, part, LDO, "IN GND EN NC OUT", ports, xy)
    add(
        "U6",
        "TPS563201",
        BUCK,
        "GND SW VIN FB EN BST",
        "GND SW 5V FB PWR_ON BST",
        (5, 12.1),
        0,
        True,
    )
    add("L1", "1uH >3A", "Inductor_SMD:L_Changjiang_FTC201612S", "1 2", "LX CORE", (3.42, 12), 90)
    add(
        "L2",
        "2.2uH >4A",
        "Inductor_SMD:L_Changjiang_FTC303012D",
        "1 2",
        "SW AUX18",
        (5, 16.35),
        -90,
        True,
    )
    add(
        "Y1",
        "48MHz CL6p",
        "Crystal:Crystal_SMD_2016-4Pin_2.0x1.6mm",
        "X1 GND X2 GND",
        "HSE_IN GND HSE_OUT GND",
        (8.89, 6.5),
        0,
        True,
    )
    for i, n in enumerate(["SWDIO", "SWCLK", "NRST", "BOOT0", "BOOT1", "3V3", "GND"], 1):
        # C5 SMD pads 23..26 rotated into board top view, USB at top.
        debug = {
            1: (7.658436, 1.797116),
            2: (10.185376, 1.797116),
            3: (7.658436, 4.337116),
            7: (10.185376, 4.337116),
        }
        add(
            f"TP{i}",
            n,
            "N6:Debug" if i in debug else "N6:Probe",
            "TP",
            [n],
            debug.get(i, (4.39 + 1.5 * (i - 1), 19.85)),
            0,
            True,
        )
    for i, (value, n1, n2) in enumerate(
        [
            ("5.1k", "CC1", "GND"),
            ("5.1k", "CC2", "GND"),
            ("200R 1%", "TUNE", "GND"),
            ("10k", "BOOT0", "GND"),
            ("10k", "BOOT1", "GND"),
            ("10k", "QS_NCS1", "3V3"),
            ("10k", "QS_IO2", "3V3"),
            ("10k", "QS_IO3", "3V3"),
            ("13.4k", "AUX18", "FB"),
            ("10k", "FB", "GND"),
            ("470k", "PWR_ON", "GND"),
            ("2R", "LX", "SNUB"),
        ],
        1,
    ):
        add(f"R{i}", value, "Resistor_SMD:R_0201_0603Metric", "1 2", [n1, n2])
    caps = [
        ("5V", "10u", 2),
        ("5V", "1u", 2),
        ("3V3", "1u", 2),
        ("3V3", "100n", 7),
        ("AON18", "1u", 1),
        ("AON18", "100n", 2),
        ("USB33", "1u", 1),
        ("AUX18", "10u", 2),
        ("AUX18", "1u", 3),
        ("AUX18", "100n", 6),
        ("CORE", "15u", 4),
        ("CORE", "1u", 5),
        ("V08CAP", "4.7u", 1),
        ("NRST", "100n", 1),
        ("SNUB", "2.2n", 1),
        ("HSE_IN", "8p", 1),
        ("HSE_OUT", "8p", 1),
        ("BST", "100n", 1),
    ]
    i = 0
    for n, v, count in caps:
        for _ in range(count):
            i += 1
            size = (
                "0603_1608"
                if v in ("15u", "10u")
                else "0402_1005"
                if v in ("1u", "4.7u", "2.2n")
                else "0201_0603"
            )
            add(
                f"C{i}",
                v,
                f"Capacitor_SMD:C_{size}Metric",
                "1 2",
                [n, "SW" if n == "BST" else "GND"],
            )
    return parts

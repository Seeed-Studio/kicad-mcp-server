"""Small, explicit circuit blocks shared by carrier templates and the MCP API."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..server import mcp
from .schematic_design import Part, Section, create_schematic_from_connections

Net = Annotated[str, Field(pattern=r"^[A-Za-z0-9_+.-]{1,24}$")]


class Block(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Header(Block):
    kind: Literal["header"] = "header"
    ref: str = Field(pattern=r"^J[1-9][0-9]*$")
    value: str = Field(min_length=1, max_length=18)
    pins: list[Net | None] = Field(min_length=2, max_length=8)
    socket: bool = False


class Bypass(Block):
    kind: Literal["bypass"] = "bypass"
    ref: str = Field(pattern=r"^C[1-9][0-9]*$")
    supply: Net
    ground: Net
    value: str = "100n"
    package: Literal["0603", "0805"] = "0603"


class Pullups(Block):
    kind: Literal["i2c_pullups"] = "i2c_pullups"
    first: int = Field(ge=1)
    supply: Net
    sda: Net
    scl: Net
    value: str = "4.7k"


class I2SMicrophone(Block):
    kind: Literal["ics43434"] = "ics43434"
    supply: Net = "3V3"
    ground: Net = "GND"
    clock: Net = "BCLK"
    ws: Net = "WS"
    data: Net = "MIC_SD"
    channel: Literal["left", "right"] = "left"
    mic: str = Field(default="MK1", pattern=r"^MK[1-9][0-9]*$")
    capacitor: str = Field(default="C1", pattern=r"^C[1-9][0-9]*$")
    pulldown: str = Field(default="R3", pattern=r"^R[1-9][0-9]*$")


class I2SAmplifier(Block):
    kind: Literal["max98357a"] = "max98357a"
    supply: Net = "5V"
    ground: Net = "GND"
    clock: Net = "BCLK"
    ws: Net = "WS"
    data: Net = "AMP_DIN"
    positive: Net = "SPK_P"
    negative: Net = "SPK_N"
    ref: str = Field(default="U1", pattern=r"^U[1-9][0-9]*$")
    bulk: str = Field(default="C2", pattern=r"^C[1-9][0-9]*$")
    ceramic: str = Field(default="C5", pattern=r"^C[1-9][0-9]*$")


class PanelBus(Block):
    supply: Net = "VCC"
    ground: Net = "GND"
    sda: Net = "SDA"
    scl: Net = "SCL"


class SettingsMemory(PanelBus):
    kind: Literal["24lc256"] = "24lc256"
    ref: str = Field(default="U1", pattern=r"^U[1-9][0-9]*$")


class PanelKeys(PanelBus):
    kind: Literal["tca9534_keys"] = "tca9534_keys"
    ref: str = Field(default="U2", pattern=r"^U[1-9][0-9]*$")
    first: int = Field(default=1, ge=1)


class ProtectedRail(Block):
    kind: Literal["fused_rail"] = "fused_rail"
    source: Net = "3V3"
    supply: Net = "VCC"
    ground: Net = "GND"


CircuitBlock = Annotated[
    Header
    | Bypass
    | Pullups
    | I2SMicrophone
    | I2SAmplifier
    | SettingsMemory
    | PanelKeys
    | ProtectedRail,
    Field(discriminator="kind"),
]


def expand_blocks(blocks):
    parts = {}
    nets = {}
    unused = []
    pullup_lines = set()

    def add(ref, value, symbol, footprint, pins):
        if ref in parts:
            raise ValueError(f"Duplicate reference {ref}")
        parts[ref] = Part(ref=ref, value=value, symbol=symbol, footprint=footprint)
        for number, name in enumerate(pins, 1):
            endpoint = f"{ref}.{number}"
            if name is None:
                unused.append(endpoint)
            else:
                nets.setdefault(name, []).append(endpoint)

    for block in blocks:
        if isinstance(block, Header):
            count = len(block.pins)
            prefix = "PinSocket" if block.socket else "PinHeader"
            add(
                block.ref,
                block.value,
                f"Connector_Generic:Conn_01x{count:02}",
                f"Connector_{prefix}_2.54mm:{prefix}_1x{count:02}_P2.54mm_Vertical",
                block.pins,
            )
        elif isinstance(block, PanelBus):
            v, g, d, c = block.supply, block.ground, block.sda, block.scl
            if len({v, g, d, c}) != 4:
                raise ValueError("Separate I2C signals and rails")
            if isinstance(block, SettingsMemory):
                # KiCad 10's 24LC256 inherits this exact pin map.
                add(
                    block.ref,
                    "24LC256",
                    "Memory_EEPROM:24LC16",
                    "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
                    [g, g, g, g, d, c, g, v],
                )
            else:
                keys = [f"KEY{block.first + i}" for i in range(2)]
                add(
                    block.ref,
                    "TCA9534DW",
                    "Interface_Expansion:TCA9534",
                    "Package_SO:SOIC-16W_7.5x10.3mm_P1.27mm",
                    [g, g, g, *keys, None, None, g, *([None] * 5), c, d, v],
                )
                for i, key in enumerate(keys, block.first):
                    add(
                        f"SW{i}",
                        "PTS810",
                        "Switch:SW_Push",
                        "Button_Switch_SMD:SW_SPST_PTS810",
                        [key, g],
                    )
                    add(f"R{i}", "10k", "Device:R", "Resistor_SMD:R_0603_1608Metric", [v, key])
        elif isinstance(block, ProtectedRail):
            if len({block.source, block.supply, block.ground}) != 3:
                raise ValueError("Fuse needs separate source and load")
            add(
                "F1",
                "PTC 100mA",
                "Device:Polyfuse",
                "Fuse:Fuse_1206_3216Metric",
                [block.source, block.supply],
            )
            add(
                "D1",
                "TVS 3V3 BI",
                "Device:D_TVS",
                "Diode_SMD:D_SOD-323",
                [block.supply, block.ground],
            )
        elif isinstance(block, I2SMicrophone):
            if len({block.supply, block.ground, block.clock, block.ws, block.data}) != 5:
                raise ValueError("Microphone requires five distinct nets")
            lr = block.ground if block.channel == "left" else block.supply
            add(
                block.mic,
                "ICS-43434",
                "Sensor_Audio:ICS-43434",
                "Sensor_Audio:InvenSense_ICS-43434-6_3.5x2.65mm",
                [block.ws, lr, block.ground, block.clock, block.supply, block.data],
            )
            add(
                block.capacitor,
                "100n",
                "Device:C",
                "Capacitor_SMD:C_0603_1608Metric",
                [block.supply, block.ground],
            )
            add(
                block.pulldown,
                "100k",
                "Device:R",
                "Resistor_SMD:R_0603_1608Metric",
                [block.data, block.ground],
            )
        elif isinstance(block, I2SAmplifier):
            v, g = block.supply, block.ground
            if len({v, g, block.data, block.ws, block.clock, block.positive, block.negative}) != 7:
                raise ValueError("Amplifier requires seven distinct nets")
            add(
                block.ref,
                "MAX98357A",
                "MediaAudio:MAX98357A",
                "Package_DFN_QFN:TQFN-16-1EP_3x3mm_P0.5mm_EP1.23x1.23mm",
                [
                    block.data,
                    None,
                    g,
                    v,
                    None,
                    None,
                    v,
                    v,
                    block.positive,
                    block.negative,
                    g,
                    None,
                    None,
                    block.ws,
                    g,
                    block.clock,
                    g,
                ],
            )
            add(block.bulk, "10u", "Device:C", "Capacitor_SMD:C_0805_2012Metric", [v, g])
            add(block.ceramic, "100n", "Device:C", "Capacitor_SMD:C_0603_1608Metric", [v, g])
        elif isinstance(block, Bypass):
            if block.supply == block.ground:
                raise ValueError(f"{block.ref} requires distinct supply and ground nets")
            size = "0805_2012Metric" if block.package == "0805" else "0603_1608Metric"
            add(
                block.ref,
                block.value,
                "Device:C",
                f"Capacitor_SMD:C_{size}",
                [block.supply, block.ground],
            )
        elif isinstance(block, Pullups):
            lines = (block.sda, block.scl)
            if len({block.supply, *lines}) != 3 or pullup_lines.intersection(lines):
                raise ValueError("Use distinct I2C lines and one pull-up pair per bus")
            pullup_lines.update(lines)
            for number, line in enumerate(lines, block.first):
                add(
                    f"R{number}",
                    block.value,
                    "Device:R",
                    "Resistor_SMD:R_0603_1608Metric",
                    [block.supply, line],
                )
        else:
            raise ValueError("Unsupported circuit block")
    if not 1 <= len(parts) <= 18:
        raise ValueError("Expand to 1-18 parts per sheet")
    dangling = [net for net, pins in nets.items() if len(pins) < 2]
    if dangling:
        raise ValueError(f"Unpaired block nets {dangling}. Use null for unused header pins")
    return list(parts.values()), nets, unused


@mcp.tool()
async def create_schematic_from_blocks(
    output_dir: str,
    blocks: list[CircuitBlock],
    title: str = "",
    sections: list[Section] | None = None,
    power_inputs: list[str] | None = None,
    auto_sections: bool = False,
) -> dict:
    """Build a KiCad 10 schematic from header, bypass, ics43434 and i2c_pullups blocks.

    Join pins by exact net name. Header pins run from pin 1 and null marks unused pins.
    Pullups use R{first} for SDA and the next reference for SCL. Up to 18 parts with sections.
    Use auto_sections for automatic connection-based grouping without manual sections.
    For ics43434 declare externally driven rails in power_inputs.
    Select values and packages for the actual load and bus. Outputs include a reusable pin map.
    """
    parts, nets, unused = expand_blocks(blocks)
    result = await create_schematic_from_connections(
        output_dir, parts, nets, unused, sections, title, power_inputs, auto_sections
    )
    return {
        **result,
        "parts": [part.model_dump() for part in parts],
        "nets": nets,
        "no_connect": unused,
    }

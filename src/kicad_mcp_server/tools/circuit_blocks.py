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


CircuitBlock = Annotated[Header | Bypass | Pullups, Field(discriminator="kind")]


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
    if not 1 <= len(parts) <= 12:
        raise ValueError("Expand to 1-12 parts per sheet")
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
) -> dict:
    """Build a KiCad 10 schematic from header, bypass and i2c_pullups blocks.

    Join pins by exact net name. Header pins run from pin 1 and null marks unused pins.
    Pullups use R{first} for SDA and the next reference for SCL. Up to 12 parts.
    Select values and packages for the actual load and bus. Outputs include a reusable pin map.
    """
    parts, nets, unused = expand_blocks(blocks)
    result = await create_schematic_from_connections(
        output_dir, parts, nets, unused, sections, title
    )
    return {
        **result,
        "parts": [part.model_dump() for part in parts],
        "nets": nets,
        "no_connect": unused,
    }

"""Local KiCad symbol for the MAX98357A TQFN-16 with passive exposed pad."""

from pathlib import Path
from shutil import copyfile

ID = "MediaAudio:MAX98357A"
TABLE = '(sym_lib_table (version 7) (lib (name "MediaAudio")(type "KiCad")(uri "${KIPRJMOD}/MediaAudio.kicad_sym")(options "")(descr "Media audio")))'

# Analog Devices MAX98357A/MAX98357B data sheet, TQFN pin description.
# EP is not internally connected. The board supplies its thermal ground connection.
PINS = [
    ("DIN", "input", 0, 3),
    ("GAIN", "passive", 0, -2),
    ("GND", "power_in", 1, -1),
    ("~{SD_MODE}", "input", 0, -1),
    ("NC", "no_connect", 1, 0),
    ("NC", "no_connect", 0, -3),
    ("VDD", "power_in", 0, 4),
    ("VDD", "passive", 1, 4),
    ("OUTP", "output", 1, 3),
    ("OUTN", "output", 1, 2),
    ("GND", "passive", 1, -2),
    ("NC", "no_connect", 1, 1),
    ("NC", "no_connect", 0, 0),
    ("LRCLK", "input", 0, 1),
    ("GND", "passive", 1, -3),
    ("BCLK", "input", 0, 2),
    ("EP", "passive", 1, -4),
]


def symbol():
    items = []
    for number, (name, kind, right, row) in enumerate(PINS, 1):
        x = 10.16 if right else -10.16
        items.append(
            f'(pin {kind} line (at {x} {row * 2.54} {180 * right}) (length 2.54) (name "{name}" (effects (font (size 1 1)))) (number "{number}" (effects (font (size 1 1)))))'
        )
    return f"""(symbol "MAX98357A" (pin_names (offset 0.5)) (in_bom yes) (on_board yes)
        (property "Reference" "U" (at 0 15.24 0) (effects (font (size 1.27 1.27))))
        (property "Value" "MAX98357A" (at 0 12.7 0) (effects (font (size 1.27 1.27))))
        (symbol "MAX98357A_0_1" (rectangle (start -7.62 11.43)(end 7.62 -11.43)
          (stroke (width 0.254)(type default)) (fill (type background))))
        (symbol "MAX98357A_1_1" {" ".join(items)}))"""


def write_library(folder):
    (folder / "sym-lib-table").write_text(TABLE, encoding="utf8")
    (folder / "MediaAudio.kicad_sym").write_text(
        f'(kicad_symbol_lib (version 20241209) (generator "kicad_symbol_editor") {symbol()})',
        encoding="utf8",
    )


def copy_library(source: Path, folder: Path):
    table = source.parent / "sym-lib-table"
    if table.is_file() and table.read_text(encoding="utf8").strip() == TABLE:
        for name in ("sym-lib-table", "MediaAudio.kicad_sym"):
            copyfile(source.parent / name, folder / name)

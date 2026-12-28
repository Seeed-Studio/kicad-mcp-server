# 3.3 V LED indicator

Open indicator.kicad_pro in KiCad 10. The 25 × 16 mm two-layer board connects
J1.1 (3V3) through R1 (330 Ω, 0603) to the anode of D1 (red, 0603).
Its cathode returns to J1.2 (GND). All tracks are 0.30 mm wide on F.Cu.

![Top view](top.png)

To regenerate, call the MCP tool create_led_indicator with output_dir set to
a **new** directory. Install KiCad 10, its standard symbols and footprints,
and the bundled Python with pcbnew first. Set KICAD_PYTHON if needed.

The generator exports a KiCad XML netlist, validates the expected six pad
assignments, writes the board, reloads it and runs ERC and DRC with schematic
parity enabled. Inspect erc.json and drc.json for findings and ignored checks.
A failed run can leave partial files. Use a fresh directory for each run.
The preview is a separate export using kicad-cli pcb render.

This example uses fixed placements and routes for these three components.
It does not update existing designs. Verify the selected LED package,
polarity, forward voltage and current before manufacturing.

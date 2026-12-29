# I²C 转接板

用 KiCad 10 打开 [board/design.kicad_pro](board/design.kicad_pro)，或查看[原理图 PDF](board/design.pdf)。J1 和 J2 都是 2.54 mm 单排针，按 1 至 4 脚依次连接 SDA、SCL、3V3 和 GND。两端直接相通，没有电平转换或隔离。供电来自主机。两颗 4.7 kΩ 上拉为示例值，连接外设前需核对总线上已有的上拉和总线负载。

## 复现步骤

1. 将 [input.json](input.json) 作为 `create_schematic_from_blocks` 的参数，补充新的 output_dir。工具展开六个器件，生成原理图、PDF、网表和 ERC 报告。
2. 将返回的 schematic 路径作为 `create_pcb_from_schematic` 的 schematic_path。指定新目录，板宽 38 mm、板高 24 mm，fixed_positions_mm 为 `{"J1":[6,8],"J2":[32,8]}`，capacitor_targets 为 `{"C1":"J1.3","C2":"J2.3"}`，ground_net 为 `/GND`。
3. 用 `route_placed_pcb` 将布局复制到新目录并布线，ground_net 为 `/GND`，net_widths_mm 为 `{"/3V3":0.5}`。用 `review_pcb_design` 按相同地网和线宽复核。

示例的 ERC、DRC、图板差异及未连接项均为零。另有 17 条[布局布线审查提醒](board/review.json)，尚未完成硬件实测。

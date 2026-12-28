# XIAO Media 01 多媒体接口验证板

用 KiCad 10 打开 carrier/design.kicad_pro。两排 2.54 mm 母座安装普通版 XIAO ESP32S3，USB 朝上。模块通过短线接至排针。各排从上至下按丝印连接，方焊盘为 1 脚。排针顺序为本板定义，接线前逐一核对模块。本板没有板载显示屏、麦克风、扬声器或功率放大器。

| 接口 | 自上而下 | 约束 |
|---|---|---|
| J3 MIC | 3V3, BCLK, WS, MIC_SD, GND | 外接标准 I²S 数字麦克风，模块自行设定左右声道 |
| J4 AMP | 5V, GND, AMP_DIN, WS, BCLK | 仅接兼容 3.3 V 逻辑的 I²S 功放模块，不可直连扬声器 |
| J5 DISPLAY | 3V3, GND, MOSI, SCK, LCD_CS, LCD_DC | 只写 SPI 屏，模块自行处理复位和背光。没有 MISO |
| J6 I2C | SDA, SCL, 3V3, GND | 两个 4.7k 上拉，模块自带上拉时复核等效阻值 |

按 [Seeed 官方引脚表](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) 分配。D0 / GPIO1 为 BCLK，D1 / GPIO2 为 WS，D2 / GPIO3 空置。D3 / GPIO4 输入麦克风数据。D4 和 D5 用于 I²C。D6 / GPIO43 和 D7 / GPIO44 分配给屏幕 DC、CS，不能同时用作串口，检查启动日志影响。D8 / GPIO7 为 SCK，D9 / GPIO8 输出功放数据，D10 / GPIO9 为 MOSI。录放共享时钟，必须使用兼容的帧格式与采样率。没有验证其他 XIAO 型号、Sense 扩展模块、驱动或固件。

## 工程复核

create_xiao_media_carrier 接受新目录 output_dir。sheet 为原理图，placed 为中间布局，carrier 是最终版本，以其中 drc.json 和 review.json 为准。双面黑油、白字和沉金。整个设计针对线接模块，外设尺寸不计入板框。

本版是连通性样板。供电直接来自 XIAO 的 5V 与 3V3，不支持同时外部回灌，未验证功放及屏幕峰值电流。不要直接驱动大功率负载。两条电源网线宽均为 0.25 mm。使用前需核算 USB、排针和稳压器供电余量及压降，复核地回路并完成原型实测。
审查记录 79 段参考地缺口提示、13 处转角提示。2015 个对侧铜皮采样点中 502 个未命中地铜，包括焊盘避空。需逐项复核，不能据此推算信号完整性或量产通过率。

## 加宽电源走线的候选版

用 KiCad 10 打开 [wide-power/design.kicad_pro](wide-power/design.kicad_pro)。当前生成器把这个方案输出到新工程的 carrier 目录。本仓库保留原版 carrier 供比较。

| 指标 | 原版 | 候选版 |
|---|---:|---:|
| 5V 和 3V3 最小线宽（mm） | 0.25 | 0.50 |
| 3V3 总长度（mm） | 133.29 | 108.40 |
| 走线段数 | 136 | 128 |
| 过孔 | 23 | 24 |
| 参考地缺口提示 | 79 | 70 |
| 转角提示 | 13 | 12 |

两版 ERC、DRC、图板差异及未连接项均为零。表中只比较相同类别的几何提示，原版报告没有设置电源线宽门限。候选版按 0.50 mm 检查两条电源网，该宽度用于布线实验，未核定载流能力。见[候选版报告](wide-power/review.json)。

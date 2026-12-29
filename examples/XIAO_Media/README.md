# XIAO Media 01 多媒体接口验证板

## Rev B 板载录放音原型

[KiCad 工程](rev-b-audio/design.kicad_pro) · [原理图](rev-b-audio/design.pdf) · [引脚表](rev-b-audio/ports.json) · [检查报告](rev-b-audio/review.json)

调用 `create_xiao_media_carrier`，在新输出目录同时启用 `onboard_mic` 和 `onboard_amp`。MK1 取代 J3，U1 为 MAX98357A，功放与麦克风共享 BCLK 和 WS。录音数据走 D3，播放数据走 D9。SD_MODE 接 5V 选左声道，GAIN 保持开路。J5 屏幕和 J6 扩展接口保留。

**J4 已改成两脚桥接扬声器输出。** 1 脚 SPK_N，2 脚 SPK_P。扬声器跨两脚连接，两端均不可接地。不要套用下方外接功放接线表。

按 [Analog Devices 数据手册](https://www.analog.com/media/en/technical-documentation/data-sheets/max98357a-max98357b.pdf) 连接 C2 10 µF、C5 100 nF 和裸露焊盘。项目内 MediaAudio 符号将裸露焊盘定义为无源并接地。复制工程时保留 sym-lib-table 和 MediaAudio.kicad_sym。

示例 ERC、DRC、图板差异及未连接均为零。仍有 85 条审查提醒。未核定 USB 供电余量、持续输出功率、扬声器负载、热阻、声学和 EMI，不能依据布线检查结果直接认定可满功率使用。

## Rev B 板载麦克风原型

[打开 KiCad 工程](rev-b-mic/design.kicad_pro) · [原理图](rev-b-mic/design.pdf) · [引脚表](rev-b-mic/ports.json) · [审查报告](rev-b-mic/review.json)

用 `create_xiao_media_carrier` 传入新目录和 `onboard_mic: true` 复现。保持其余参数默认。MK1 取代 J3，功放、显示和 I²C 仍使用外接模块。J1、J2、J4、J5、J6 接线与下方外接版相同。

按 [ICS-43434 数据手册](https://invensense.tdk.com/wp-content/uploads/2016/02/DS-000069-ICS-43434-v1.2.pdf) 连接。WS 接 D1，时钟接 D0，数据输出接 D3，LR 接地选左声道。C1 为 100 nF 去耦，R3 为 100 kΩ 数据下拉。3V3 和 GND 由 XIAO 引入。原理图的 PWR_FLAG 用于声明外部供电。

MK1 位于正面，声孔向背面开口。KiCad 10 标准封装导出的非金属化孔直径为 0.50 mm，孔中心相对板框左上角向右 8.05 mm、向下 10.73 mm。组装前复核封装、钢网、外壳开孔和声学密封，不要遮住进声孔。

示例 ERC、DRC、图板差异和未连接均为零。另有 75 条参考地缺口和 3 条转角提醒。尚未实测供电、录音、底噪、声学响应或全双工运行。此原型不包含板载功放或存储卡座。

## 外接麦克风版本

用 KiCad 10 打开[分区版工程](sectioned/design.kicad_pro)，也可以直接[查看原理图 PDF](sectioned/design.pdf)。分区版采用电容旋转和 compact 布线，保留了原版引脚连接。[上一版工程](return-path/design.kicad_pro)可用于对照。原始方案保存在 carrier 目录。两排 2.54 mm 母座安装普通版 XIAO ESP32S3，USB 朝上。模块通过短线接至排针。各排从上至下按丝印连接，方焊盘为 1 脚。排针顺序为本板定义，接线前逐一核对模块。本板没有板载显示屏、麦克风、扬声器或功率放大器。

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

用 KiCad 10 打开 [wide-power/design.kicad_pro](wide-power/design.kicad_pro)。本仓库保留原版 carrier 供比较。

| 指标 | 原版 | 候选版 |
|---|---:|---:|
| 5V 和 3V3 最小线宽（mm） | 0.25 | 0.50 |
| 3V3 总长度（mm） | 133.29 | 108.40 |
| 走线段数 | 136 | 128 |
| 过孔 | 23 | 24 |
| 参考地缺口提示 | 79 | 70 |
| 转角提示 | 13 | 12 |

两版 ERC、DRC、图板差异及未连接项均为零。表中只比较相同类别的几何提示，原版报告没有设置电源线宽门限。候选版按 0.50 mm 检查两条电源网，该宽度用于布线实验，未核定载流能力。见[候选版报告](wide-power/review.json)。

## 利用同网金属化通孔换层

当前生成器在新工程的 carrier 目录输出这个方案。布线时允许利用同网金属化通孔换层，在有地铜铺设的设计中优先避开对侧已有的走线和焊盘。两条电源网仍为 0.50 mm。

| 指标 | wide-power | return-path |
|---|---:|---:|
| 额外过孔 | 24 | 11 |
| 走线总长（mm） | 602.90 | 612.83 |
| 对侧未命中地铜的采样点 | 471 / 1951 | 379 / 1908 |
| 参考地缺口提示 | 70 | 63 |
| 转角提示 | 12 | 13 |

新方案的 ERC、DRC、图板差异和未连接均为零。采样反映走线对侧的地铜覆盖情况，无法证明回流连续性。转角提示增加一处，需按[审查报告](return-path/review.json)中的坐标复核。

## Rev B 控制板

打开 [控制板工程](rev-b-panel/design.kicad_pro) 或 [原理图](rev-b-panel/design.pdf)。用 `create_media_panel` 重建。52 × 40 mm 黑油双层板，用四芯线把音频板 J6 与控制板 J1 同序连接。两端从 1 脚起为 SDA、SCL、3V3、GND。J2 从 1 脚起为 GND、VCC、SCL、SDA，适配外接 3.3 V OLED。请核对模块针序。保留原板 J5 的只写 SPI 接口，D9 已用于功放，不可接 SPI MISO。

| 部件 | 地址 | 用途 |
|---|---|---|
| [24LC256](https://www.microchip.com/en-us/product/24lc256) | 0x50 | 32 KiB 设置存储，WP 接地。原理图使用 KiCad 同引脚基符号 24LC16，采购以 Value 为准 |
| [TCA9534DW](https://www.ti.com/product/TCA9534/part-details/TCA9534DWR) | 0x20 | P0、P1 低有效按键，启动后将 P2 至 P7 设为低输出 |
| 可选 SSD1306 | 0x3C | 128 × 64 外接显示 |

KiCad 10.0.1 检查结果为 112 段走线、20 个过孔，ERC、DRC、图板差异、未连接均为零。查看 [审查结果](rev-b-panel/review.json)。F1 和 D1 仅保护控制板供电支路，100 mA 是候选保持电流。TVS、保险丝准确料号、压降、OLED 峰值、电缆电容、并联上拉、XIAO 电源余量和功放散热仍需核实。不得带电插拔。未验证实物。

### MicroPython 自检

确认电源及接线后，在支持 [machine.I2S](https://docs.micropython.org/en/latest/library/machine.I2S.html) 的 XIAO ESP32S3 上运行 `mpremote run examples/XIAO_Media/rev-b-panel/bringup.py`。默认扫描 I²C、只读 16 字节、轮询按键 5 秒，再采集麦克风左声道。按键掩码应从 0 变到 1、2 或 3。采样变化仅供排查，不能判定音质。脚本在主机模拟总线上测试过，未上板。

选装 ssd1306 驱动后可将入口的 panel 调用加上 display=True。经核实负载和供电后才可单独调用 audio_test(True) 发出低幅度测试脉冲。J4 两端均不可接地。收发分时运行。

### 复核记录

[引脚报告](rev-b-audio/resources.json) 中 3V3、5V 余量为 null。请用实际负载和降额容量复算。核对 [Seeed 引脚定义](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) 时注意 D2 保留、D9 已占用。

[控制板候选对比](rev-b-panel/selection.json) 使用 1 mm 平面长度差和零焊盘外急弯作为回归测试条件。该长度差仅用于验证筛选功能。balanced 方案长度差为 0.723 mm，无焊盘外急弯。coverage 方案约为 3.10 mm，有一处焊盘外急弯，故保留 balanced。地铜未命中采样 133 / 918 仍需复核。

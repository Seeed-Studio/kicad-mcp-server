# XIAO N6 设计研究版 B

本项目是独立工程样板，未经 Seeed 或 ST 认证。用 KiCad 10 打开 XIAO_N6.kicad_pro。保留 N6.pretty、N6.kicad_sym、N6.wrl 和两个库表。芯片模型是按外形绘制的示意模型。bom.csv 是元件清单草稿，未锁定采购料号。部分元件使用项目专用简化符号，ERC 不能代替电源、引脚类型和厂商应用电路复核。

## 机械接口

板宽 17.78 mm、长 21 mm、圆角半径 1.905 mm。USB-C 朝上，外壳约伸出 1.4 mm。按引脚 1 到 14 逆时针排列，内排孔中心距 15.24 mm、间距 2.54 mm。边缘另设 14 个 0.88 mm 金属化半孔。仅设计基础 14 脚接口。按 STM32C5 背面 23–26 号落点布置调试焊盘。未实现其他扩展焊盘及电池接口。

以 [Seeed 官方库](https://github.com/Seeed-Studio/OSHW-XIAO-Series/tree/7a0866f5ac465c1e5637a8c18621ea067ef58051/Seeed%20Studio%20XIAO%20Series%20Library) 为参考。将该库目录作为参数运行 check_fit.py 可复算 fit.csv。将参考封装旋转到 USB 在上、板中心为原点，对比 SAMD21 DIP 排针与 STM32C5 SMD 载板落点。后者为母板焊盘，未将焊盘外形当作半孔钻孔数据。中心重合或落入焊盘只说明平面落点关系。背面有元件，需排针架高或设计专用开窗载板。装配前需核对壳体、插拔空间、元件高度和工装。

## 电路与风险

- MCU 为 STM32N657Z0H3Q，VFBGA142。D0–D3 作 ADC 候选，D4/D5 连接 I2C2，D6/D7 连接 USART1，D8–D10 连接 SPI3。详见 pinout.csv。VREF+ 接 1.8 V 域，不能按普通 3.3 V ADC 输入使用。
- 测试点 TP1 至 TP7 依次为 SWDIO、SWCLK、NRST、BOOT0、BOOT1、3V3、GND。启动目标为外部串行 NOR。需核对具体 Flash 型号、裸露焊盘、ROM 启动配置、镜像和 OTP。未写入或验证任何固件。
- 本版 USB VBUS 和边缘 5V 直连，无电源隔离，禁止同时接入两个电源。尚未加入完整 ESD、反灌保护与电流协商。上电前须验证 3V3 与 AON18 的上下电时序、PWR_ON 控制、SMPS 反馈及电感饱和电流、有效去耦、热设计和负载能力。未验证板上电源能安全启动。不要直接供电或批量下单。
- 6 层板，In1、In4 为地铜，In2、In3 有 CORE 和 AUX18 铜区及信号。铜区并非完整平面。最细走线 0.08 mm，设计间距 0.075 mm。含 0.1 mm 孔径、盲埋孔及盘中孔。需板厂确认叠层、钻孔纵横比、顺序压合、填孔盖铜及半孔工艺。需复核 USB 差分和回流、QSPI、晶体、开关电源大电流路径和窄颈。未完成阻抗、SI/PI、DFM、打样或实测。
- 使用 create_xiao_n6_prototype 并提供新目录 output_dir 可重建固定模板。路由数据绑定当前放置和 KiCad 10 库。改变器件、封装或布局必须重新布线。检查 erc.json 和 drc.json 的实际结果及忽略项。

## 数据来源

- [ST 引脚数据](https://github.com/STMicroelectronics/STM32_open_pin_data/blob/45c04599e2e0a788c5ed9b6218dc5a28a36041f7/mcu/STM32N657Z0HxQ.xml)，Copyright (c) 2026 STMicroelectronics，许可见 ST-LICENSE.txt。
- [STM32N657Z0 数据手册](https://www.st.com/resource/en/datasheet/stm32n657z0.pdf) 和 [AN5967](https://www.st.com/content/ccc/resource/technical/document/application_note/group2/ed/1c/28/49/da/2b/42/28/DM00979119/files/DM00979119.pdf)。
制板外观指定双面黑色阻焊、白色丝印和 ENIG 沉金。下单时需在板厂订单中明确指定黑油，阻焊图形文件本身不包含油墨颜色。

## Rev B 调试与读图

USB-C 在上、背面朝向观察者。上排从左到右为 TP2 SWCLK、TP1 SWDIO。下排为 TP7 GND、TP3 NRST。调试参考电压另取 TP6。debug.csv 包含正视和背视坐标，原点为各自视角板框左上角，单位 mm。此处对齐官方 STM32C5 载板焊盘，尚未实测夹具和探针净空。

reading.pdf 为原理图局部放大版。schematic.pdf 为 KiCad 原图。与 A 版的 43 个命名网络按位号和引脚逐项比对一致。

## STM32 引脚复核

[核对记录](pin-audit.json) 使用上方 ST 引脚 XML 的 STM32N657Z0HxQ、VFBGA142 和 U1 新导出的网表。142 个球位、43 个 Power 类型球位、11 个 XIAO 接口功能和 6 个外部存储接口功能均未发现映射冲突。expected_pin_nets 来自工程设计意图，不能证明供电接法、上电时序或启动模式正确。

重建时给 create_xiao_n6_prototype 传入本地 mcu_xml 路径。程序在布线前生成 pin-audit.json 和 [startup.json](startup.json)。即使未提供 XML 也会核对启动电路的 80 个网络端点和 5 个电阻的标称值。若发现偏差，停止回放原布局走线。

- 按 [DS14791 Rev 12 第 3.4.7 节图 4](https://www.st.com/resource/en/datasheet/stm32n657z0.pdf#page=28) 复核内部 SMPS 启动。U3 输出 3V3，U4 从 3V3 产生 AON18。PWR_ON 接 U5、U6 的使能端，另有 R11 下拉。必须实测上升与掉电时序、负载瞬态及复位关系。
- 按 [第 3.6 节](https://www.st.com/resource/en/datasheet/stm32n657z0.pdf#page=33) 复核启动源。R4、R5 分别下拉 BOOT0 和 BOOT1，不能仅凭电阻判定 BootROM 能启动。核对 OTP、TAMP 配置、XSPI 单线模式读取和有效镜像。未进行烧录。

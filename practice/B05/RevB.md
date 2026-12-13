# Banyu X1 Rev B 工作单

2026-12-13 补查了 [B 与 C.2 的 SDIO、CAN、电源、晶振及回流路径](CriticalPaths.md)。两版 D0、D2 相对 CK 的长度差仍超过 STM32F4 布线建议。已保留工程原件。

2026-12-12。保留 Rev A，独立目录新建原生工程。交付可重开工程和 ZIP、BOM、Gerber、装配与模型预览、同版网表和回流对照。`native-replay/X1-B` 为本机输出；公开源码、方法与脱敏数字，不发布第三方库或模型。

约束：保留板框、安装孔、全部接口针序和 MCU 引脚。修正 R8、去耦、电源采样和上电时序；检查中央裸焊盘禁膏。USB 采用候选叠构 JLC04161H-3313，普通外层差分，目标 90 Ω，主段 0.17/0.32 mm。要求 USB 投影避空归零，SD 时钟阻尼靠近源端、参考平面改善，两晶振同面，GND 不用走线。以重开 ERC、严格 DRC、逐针、模型绑定、BOM 及独立 Gerber 几何复核为工程验收，不能代替板厂确认和实测。

## 打开与适用范围

解压后用嘉立创 EDA 专业版打开 `BanyuX1-B/BanyuX1-B.eprj3`，保留同级 `sch` 和 `pcb`。`review` 含导出、图层预览和复审数据；Gerber 用于核查，不是生产放行。J1 USB-C、J2 外部稳压 5V/GND、J3 microSD、J4 3V3/A/B/G、J5 CANH/CANL/G、J6 3V3/TX/RX/G、J7 3V3/SCL/SDA/G、J8 3V3/CS/CK/MI/MO/G、J9 3V3/IO/CK/SO/NRST/G。外部 IO 为 3.3 V 域，ADC 输入 0–3.0 V。CR1220 仅供 RTC。保留 12 MHz 主晶振。

## 板厂截面与实板边界

[阻抗计算器](https://tools.jlc.com/jlcTools/index.html#/impedanceCalculatenew) · [使用说明](https://www.jlc.com/portal/server_guide_37381.html) · [服务指南](https://www.jlc.com/portal/s/serviceGuide)。在官网设置硬板、4 层、1.6 mm 档、外铜 1 oz、内铜 0.5 oz，普通外层差分 L1 参考 L2。使用各叠构的「根据线宽反算阻值」，不是初始显示值。线距 S1 为铜线边到边。0.18 / 0.32 mm 在 JLC04161H-2116 与 JLC04161H-3313 分别为 94.5149 与 87.2769 Ω。Rev B 选后者（不是 3313A），改为 0.17 / 0.32，主平行段中心距 0.49 mm，官网反算 **89.8039 Ω**。计算器公差栏不等同交付公差。未下单、未购买阻抗管控、未测 TDR。

官网模板成品 1.56 mm ±10%，铜/PP/铜/芯材/铜/PP/铜的标示厚度（mm）依次 0.0350 / 0.0994 / 0.0152 / 1.2650 / 0.0152 / 0.0994 / 0.0350。工程记录按 4.1.128 原生成板同尺度写入，按 zIndex 排序读回。该版 CLI 的 TLayerPhys 厚度说明与原生默认板的盘值尺度不一致，因此另附 `stackup.json`，以官网叠构和实际订单确认为准，不臆填未知 Dk。局部有同面铜、连接器分叉、ESD 焊盘和扇出，官网单截面不代表整链路。打样前须按同面铜距复算共面段，确认生产叠构和公差。

## 复核结果

| 项目 | Rev A | Rev B |
| --- | ---: | ---: |
| USB D+ / D− 线中心跨 L2 缺口（mm） | 1.121 / 0.846 | 0 / 0 |
| R23 前 SD 时钟线长（mm） | 16.917 | 1.500 |
| SD 时钟两侧换层孔合计 | 4 | 2 |
| SD 时钟额外缺口（mm） | 8.335 | 0 |
| C25 至最近 MCU VDD 焊盘直距（mm） | 23.698 | 2.511 |
| VDDA 到 C10 / C11 直距（mm） | 5.772 / 8.857 | 1.705 / 2.371 |
| VCAP1 / VCAP2 走线（mm） | 5.164 / 5.288 | 1.807 / 1.621 |
| 总过孔数 | 222 | 204 |

Rev B：99 件、99 模型绑定、356 脚、73 有效网、745 段非地线、71 颗地孔。ERC、严格 DRC 和详细 8 组均零。格式校验无错误或警告，每份 1 条 REF_UNVERIFIABLE 信息。顶面丝印距阻焊开窗最小估算约 0.053 mm，需 DFM 确认。U6 中央已禁膏，1–4 开口仍在。R8 按实际 1 Ω 改标，72 项阻容一致。R5/R6 改 3 kΩ/1 kΩ，外电源优先阈值名义 4.0 V；R3/R4 改 39 kΩ/47 kΩ；C21 10 nF，C29 4.7 nF；双 ADC 前级 4.7 kΩ/100 nF，理想单极点约 339 Hz，需确认传感器带宽。电感输出与 C4/C5 走同面 0.55 mm 铜线，VOS 独立回到 C4。两晶振网络均无换层。

**尚有风险**：额外缺口排除同网过孔半径 0.65 mm，按相邻铺铜投影计算，非电流仿真。SD 时钟仍有两个换层孔及约 2.46 mm 自身避空，底层参考 L3 电源而非 L2 地；需核跨面耦合和阻尼。SD_D0 额外缺口由 3.455 增至 7.751 mm、D2 从 4.217 增至 5.384 mm；D1 从 12.904 降至 3.699 mm。HSE_OUT 仍跨约 0.62 mm 避空。板厂压合、热插拔、模拟精度、SDIO 时序、CAN、固件、连续写卡及掉电保持均未实测。

## 从赛项目录复跑

适用 Windows、Python 3.12、NumPy、Numba、Pillow、Shapely 与嘉立创专业版 4.1.128，建库联网。以下只针对新目录，不能对已有人工作业的工程执行写入。`revB.json` 为本版冻结坐标，库变动需重新核对。各命令须成功才可继续。

```powershell
$env:BANYU_X1_REV='B'
$env:BANYU_X1_RUN='X1-B-' + (Get-Date -Format yyyyMMddHHmmss)
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -B -X utf8 practice/B05/x1.py init place units wire format check compare sync layout tracks pour drc board
& $py -B -X utf8 practice/B05/art.py
& $py -B -X utf8 practice/B05/x1.py check compare final model
& $py -B -X utf8 practice/B05/view.py
& $py -B -X utf8 practice/B05/release.py
& $py -B -X utf8 practice/B05/revb.py --check
```

在已有 Rev B 本地证据目录仅运行最后两项可复核。本次分阶段建板，完整包解压后独立重开检查；未做第二次空目录全流程对照。局部搜索的调用顺序为 `copper.py BOOT1 IMU_INT IMU_CS IMU_SCK IMU_MOSI IMU_RDY SD_D0 NRST SD_VCC SPI_MOSI SPI_MISO SPI_SCK SD_CMD UART_TX SWDIO` 后接 `revb.py`，产生的 `finished.json` 仅供复核，绝不自动覆盖已验收铜线。

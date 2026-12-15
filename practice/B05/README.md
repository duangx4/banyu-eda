# B05 · Banyu X1 原生工程工作单

输入为 experiments/banyu-bench/B05/brief.txt 及 evidence/banyu-bench/B05/resources.json。以首次候选为起点，按实际器件库、数据手册和布局修改；本阶段不是无工具模型首答。沿用 555-native 的原生 CLI 隔离会话和导出流程，不导入其他 EDA 格式。仅在 native-replay/X1 内新建。

目标：交付 60 × 45 mm 原生可编辑工程目录和压缩包，四个 M2 孔，USB-C、外部 5V、RTC 后备、CAN、UART、SPI、I²C、双模拟输入、IMU、温湿度、存储、调试、按键灯。证据同运行目录：重开 ERC、严格 DRC、逐脚网表、模型、BOM、Gerber。设计审查和实板分开；外部 5V 优先、拔线连续性、2 kHz 实时采集写卡和掉电恢复要在实板验证。

[C.6 连续改版与待测项](CriticalResults.md)从已完成 [C.1 过孔纠错](C22.md)和 [C.2 TPS2116 输入旁路](PowerBypass.md)的基线开始。依次调整 [SDIO](SDIO.md)、[CAN 与终端](CanPair.md)、[降压回路](BuckLoop.md)和[晶振负载支线](CrystalLoop.md)。[OMP 入口](../../experiments/omp-base/README.md#连续改版)按冻结归档或已验收的前序任务预览，本机逐次确认后创建新副本。最终包已解压重开，电源性能、阻抗和实板装配待测。[连续改版记录](../../evidence/omp/chain.json) · [C.2 原始验收摘要](../../evidence/banyu-bench/B05/power-bypass-result.json) · [初次分段验证](../../evidence/omp/pcb.json)

[C.7 两处锐角修正与跨封装复核](RevC7.md)从冻结 C.6 建立副本。ADC_B 与 SD_D3 的目标锐角均已消除，主线与旁路经解压重开复核。C22 地端回流、Y2 下方地孔、板厂阻抗与实物装配待核。[复验记录、文件摘要及 DeepSeek 辅助审查结果](../../evidence/banyu-bench/B05/revC7.md)

## Rev A · 2026-12-12

解压后在嘉立创 EDA 专业版打开 `BanyuX1/BanyuX1.eprj3`，保留同级 sch、pcb 文件夹。`review/` 是同版导出物。桌面版 4.1.128 实测：99 件，99 个模型绑定，356 个逻辑针脚，73 个有效网。四层顺序为顶层、GND、3.3 V 加局部信号、底层；外层铺地，736 段非地走线，222 孔中 80 个地过孔，零 GND 导线。顶面按功能标识，底面逐针标记，顶层装配图 99 个位号。装配框是定位示意，不作实体碰撞判据。重开 ERC、严格 DRC、详细 8 组检查均为 0。格式验证两个文件各有 1 条 REF_UNVERIFIABLE 信息，错误和警告均为 0。Gerber 简化几何复核顶面丝印距开窗约 0.053 mm，底面约 0.74 mm，仍需板厂 DFM。

| 接口 | 从 1 脚开始 |
| --- | --- |
| J1 / J2 / J3 | USB-C FS / 外部稳压 +5V、GND / microSDHC |
| J4 | 3.3 V、模拟 A、模拟 B、地（输入 0–3.0 V） |
| J5 | CANH、CANL、地，SW3 的 1–2 闭合接入 120 Ω |
| J6 | 3.3 V、板端 TX、板端 RX、地 |
| J7 | 3.3 V、SCL、SDA、地 |
| J8 | 3.3 V、CS、SCK、MISO、MOSI、地 |
| J9 | 参考 3.3 V、SWDIO、SWCLK、SWO、NRST、地 |

SW1 复位、SW2 用户键均低有效，库符号 1–2 和 3–4 分别常通。D1 / D2 为运行与错误指示。与无工具草案不同：Y1 为 **12 MHz**，不是 8 MHz，固件不可照抄原 PLLM；Y2 为 32.768 kHz。电源选 TPS2116 优先模式和 TPS62162 固定 3.3 V，参照 TI SLVSFG1A 表 5-1 和 SLVSAM2E 第 4 页。USB 检测改为分压，外部电源状态取自复用器。SHT40-AD1P-R2，独立 SPI1 IMU，SPI2 外扩，SDIO 四位；不含主电池或充电器。

**本版限工程审查，未获投板放行。** 须核实 IMU 保留脚、SHT40 裸焊盘、按键和电池座实物极性、SD 检测触点、晶振负载、电源阈值与浪涌、模拟源保护、电流路径、过孔工艺、四层叠层及 USB 阻抗和回流。未验证 USB 枚举前功耗、DMA 与 ADC 触发、固件编译、热插拔、实际写卡与断电丢帧。板上引出电源不是独立大电流输出，不向 3.3 V 接口输入 5 V。microSD 卡和 CR1220 电芯不在板载 BOM 内。

## 开发复核

仅对隔离副本从赛项目录运行。Python 3.12.7、NumPy 2.4.2、Numba 0.65.1、Pillow、Shapely，需配套原生 CLI、客户端及联网器件库。`BANYU_X1_RUN` 指定 native-replay 下的单一目录名，默认 X1。已有交付工程勿运行写入步骤。空目录生成顺序为 `x1.py init place units wire format check compare sync layout tracks pour drc board`，随后 `art.py`，再 `x1.py check compare final model`、`view.py`、`release.py`。冻结的 `revA.json` 只适用于本版精确封装与坐标；`copper.py` 是开发中使用的局部寻路实验，不参与固定回放。若器件库发生变化需重新审图，禁止按旧铜线直接出板。初次开发分阶段执行，未对空目录整套命令做第二次全流程复验。

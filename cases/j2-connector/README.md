# J2 电池接口改版

在 555 呼吸灯板的工程副本上验证连接器替换。验收包含原理图与 PCB 逐针核对、同版 BOM、ERC/DRC，以及线束和外壳装配。完整的三项工况和判定见[J2 工作单](../../evidence/2026-12-10-课程资料/J2改版工作单.md)。

2026-12-14，[OMP 侧插预检](../../experiments/omp-base/README.md#j2-侧插工作单)已接入。两款模型在针序和内壁位置缺失时都先追问。明确测试条件后，由本机核对极性及插拔净距。另用新建测试副本完成嘉立创保存和重开。[验收摘要](../../evidence/omp/j2.json)

## 原板基准

2026-12-11 用嘉立创EDA官方 CLI `4.1.126.e878aa07` 打开 V1 原生工程副本并重新导出。原理图和 PCB 网表均为 `J2.1 → BAT`、`J2.2 → GND`。BOM 读回 `B2B-PH-K-S(LF)(SN)`，封装为 `Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical`。原生封装内两个通孔中心距为 2.00 mm，孔径为 0.75 mm。板框外接尺寸为 40 × 28 mm。ERC 和严格 DRC 均为 0，基准工程哈希一致。

从赛项目录运行。需要 Python 3.10+、运行中的嘉立创EDA专业版桌面端，以及 PATH 上版本匹配的官方 CLI。每次指定新目录。

```powershell
python -B -X utf8 cases/j2-connector/inspect_baseline.py native-replay/j2-baseline-check
```

输出包含工程副本、两份网表、BOM、编辑器检查和 `j2-baseline.json`。原始证据位于 `native-replay/j2-baseline-20261211/`，独立复跑证据位于 `native-replay/j2-baseline-replay-20261211/`。

## 候选件初筛

选用 JST `S2B-PH-K-S(LF)(SN)` 作为首个候选。它与原件同属 PH 系列，为两针、2.00 mm 间距的侧插通孔板端件，配对壳候选为 `PHR-2`。厂商图纸给出两种板端件的通孔推荐值 `0.70 +0.10/−0 mm` 和孔距 `2.00 ±0.05 mm`，原板标称孔位和孔径在此范围内。侧插件标称本体宽 5.9 mm、长 7.6 mm、高 4.8 mm。配对组装轴向参考尺寸为 9.6 mm。从板顶面看，以 Pin 1 为原点、Pin 2 为 +X，插口朝 +Y，即朝板内。连接器本体远端距 Pin 1 为 6.25 mm，朝相反方向距板边最近 3.25 mm。[JST PH 数据手册，第 1、3 页](https://www.jst-mfg.com/product/pdf/eng/ePH.pdf)

## 工程改版和测试工况

原生改版在 V1 工程副本中使用板语绘制的侧插封装，沿用原孔位和铜盘。两次 CLI 会话分别保存和重开工程。重开后核对同版 BOM、原理图与 PCB 各 60 个针脚、J2 通孔与装配轮廓、制版包和 PCB 几何。ERC 和严格 DRC 均为 0，基准工程哈希一致。

原理图按 USB-C 输入与充电、电池接口与模式切换、555 振荡、LED 恒流驱动划成四个圆角虚线框。KiCad 导入的封装名、制造商料号、数据手册网址、符号说明、关键词、封装筛选和仿真字段隐藏在画布之外，原器件数据与 BOM 保留。嘉立创EDA 4.1.126 重开后导出整页，核对四个虚线框、中文标题、器件标注和信号线。

测试线束使用 `PHR-2` 假定线序，外壳使用一面构造内壁。假设插头拔出行程 5.0 mm，内壁最小净空 0.5 mm。测试输入和坐标约定见[工况参数](verification-fixture.json)。

| 工况 | 实跑结果 |
| --- | --- |
| 正常替换 | J2.1 → `BAT`，J2.2 → `GND`。侧插料号和封装由重开后的 BOM 读回。构造内壁距离插拔包络 1.0 mm。 |
| 反极性 | 拒绝通过。原理图和 PCB 均读到 J2.1 → `GND`、J2.2 → `BAT`，逐焊盘报告预期和实际值。 |
| 外壳干涉 | 拒绝通过。`+Y` 内壁侵入构造的插拔包络 1.0 mm，交叠范围为 X −1.95–3.95 mm、Y 12.25–13.25 mm、Z 0–4.8 mm。 |

```powershell
python -B -X utf8 cases/j2-connector/revise_connector.py native-replay/j2-revision-check --preview
python -B -X utf8 cases/j2-connector/verify_fixture.py native-replay/j2-revision-check native-replay/j2-fixture-check
```

分区版工程、`Schematic.png`（4096 × 2840）和电气检查记录见 `native-replay/j2-presentation-20261211/`。三项工况输出见 `native-replay/j2-presentation-fixtures-20261211/`，各工况的 `result.json` 和 `pins.csv` 与相应工程副本同目录。

## 待确认的实物输入

- **现有电池线束**。提供线束料号或插头配对面的清晰照片，并确认 Pin 1 对应的实际正负极。若线束资料未标线序，用断电状态下的标识或导通检查确认。
- **现有外壳**。提供装配图、CAD 文件或实际尺寸。需标明 PCB 安装基准、J2 附近内壁位置、顶部净高、插拔方向和可用空间、公差及要求的最小间隙。

按厂商参考尺寸估算，插头就位投影到板坐标 Y = 92.85 mm，与 U1 封装庭院投影的最近边缘有交叠，距 U1 标称封装本体起点约 0.15 mm。插拔过程还需核对 U1 高度、线束弯折和夹持空间。实际装配和人工用时对照待验证。

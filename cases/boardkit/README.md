# 板语通用工具箱

**跨轮办理 STM32 主控板**　运行 `./banyu.ps1 task submit '做块 STM32 主控板，接现有电源，能看供电状态。'`。终端和 JSON 委托共用任务编号。可分轮补充负载、线束和安装条件，先规划、本机确认，再试建新工程。[完整命令、委托协议和重开实测](../../evidence/omp/toolchain/terminal-pilot.md)

已复验的首版可用 `task revise` 预览 J1 换边，本机确认后在副本上重布 V12。`task compare` 生成两版装配图与输入铜线的离线对照，附原版与改版归档及共用排针表。[改版工况、局限和复跑步骤](../../evidence/omp/toolchain/terminal-pilot.md#电源入口换边)

从赛项目录运行 [banyu.ps1](../../banyu.ps1)。本页包含 STM32 主控板集成样例和赛事案例 03 双路指示板供电改版。两者共用 [BoardKit](../../tools/boardkit/) 和 [统一入口](../../experiments/omp-base/banyu.py)，没有按案例名分支。图示见[工具箱](../../docs/banyu-tools.html)和[项目规划](../../docs/项目规划.html)。

从自然语言开始可走 [OMP 题面建板](../../experiments/omp-base/README.md#题面建板)。模型选择模块和布局参数，本机从器件库生成设计，出现布线故障时回传受阻网络。下文 `kit` 沿用结构化规格，便于精确复现已确认的尺寸、接口或局部改版。两种入口的验收记录分开。

## 先运行一次

实测环境为 Windows x64、Python 3.12 和嘉立创 EDA 专业版及 CLI `4.1.128.eafc08c8`。启动器优先使用 `BANYU_PYTHON`，其次使用当前用户的 Python 3.12，最后查找 PATH 中的 Python。使用其他解释器时将 `BANYU_PYTHON` 指向其完整路径。Python 命令也可直接使用 `python -I -B -X utf8 experiments/omp-base/banyu.py` 替代 `./banyu.ps1`。

```powershell
# 新环境在选定的 Python 3.12 中安装一次
python -m pip install -r tools/boardkit/requirements.txt
./banyu.ps1 kit --list
./banyu.ps1 kit --design cases/boardkit/core.toml --use project power calculate compatibility outline
./banyu.ps1 kit --design cases/boardkit/core.toml '检查电源、LED 和板框'
```

以上检查可离线运行。预计显示 30 个器件、64 × 42 mm、5 V 侧 254.3 mA、两只 LED 约 3.0 和 1.3 mA、6 处已声明的引脚电压限制。未声明的电气条件不会自动推断。`--use` 按列出的顺序执行，中文题面按关键词选择检查。可通过 `--model deepseek` 启用 [OMP 只读选择](../../experiments/omp-base/README.md)，可能计费。模型收到题面、工具说明、每轮选择和检查计数。请勿在题面包含私有路径、网表或凭据。

## 新建主控板

建板需要 `lceda-pro` 或 `easyeda-pro` 在 PATH 中，并能通过编辑器查到器件及其 3D 模型。半离线环境要能访问所需库。`--build` 是本机发起新工程的明确命令。每次都新建目录，失败记录也保留。建板时请保留编辑器的自动会话。

```powershell
./banyu.ps1 kit --design cases/boardkit/core48-b1.toml --build
```

输出包含工程、评审包、验收记录和本地评审页。`native-replay/boardkit-*/run.json` 中 `passed=true` 且 `current=verified` 表示通过。备用 ZIP 含完整目录工程、原理图预览、丝印、装配视图、BOM、Gerber 和验收摘要。打开评审页所在目录的 `BanyuCore48B1/BanyuCore48B1.eprj3` 可编辑独立副本。移动目录时保留原生工程下的 `pcb` 和 `sch`。评审页反映导出时状态，手工改板后应另做检查。

原版 `core.toml` 和 `core48.toml` 保留用于历史对照和只读检查。按现有封装净距目标分别有 4 组和 3 组需复核，重新建板会在布线前停止。

[主控规格](core.toml)使用 STM32F103C8T6、内部时钟、复位、SWD、串口、I²C 及 4 路模拟输入。J1 的 1 脚为正、2 脚为地。12 V 直流经金升阳 `C86735` 降至 5 V，再经 `C51118` 稳压至 3.3 V，分别用 D1、D2 指示。J6 从 1 到 4 脚依次为 GND、5 V、3.3 V、GND。12 V 输入未增加反接或浪涌保护，不作热插拔设计。接口电平、插头方向、装配、工艺和温升需复核。

负载为样机假设。5 V 外接 150 mA，3.3 V 负载 100 mA，另计两只 LED，压降按 2 V 估算。降压模块按 80% 效率估算，线性稳压级按输入输出电流相等计入，未计静态电流与启动瞬态。5 V 侧约 254.3 mA，3.3 V 侧约 101.3 mA，线性稳压损耗约 172 mW。功耗预算、几何初筛和编辑器验收均不能证明实板性能。

## 主控板 Rev B 全引脚版

[Rev B.1 电源区间距调整](core48-b1.toml)保留 Rev B 的板框、接口和全部 48 个引脚位置。运行 `./banyu.ps1 kit --design cases/boardkit/core48-b1.toml --build` 可独立重建。参见[装配间距对照](../../evidence/omp/toolchain/core48-spacing.png)和[复验结果](../../evidence/omp/toolchain/README.md)。

[core48.toml](core48.toml) 是从 Rev A 派生的独立输入。保留 J1 至 J6 的脚序、电源、两路 LED、复位、内部时钟及启动电阻。板框由 64 × 42 mm 扩至 82 × 48 mm，原安装空间和接口位置需重新核对。四条 `C49423287` 直排针均为 1×12、2.54 mm 间距。以装配面朝上、12 V 插座在左为准，方焊盘为每排第 1 针。脚位参照 ST DS5319 Rev 20 第 26 页图 8 和嘉立创 `C8734` 的实际引脚。

| 排针 | U1 物理脚号 | 读数方向 | 首末丝印 |
| --- | --- | --- | --- |
| J7 | 1 至 12 | 左排从上到下 | VBAT 至 PA2 |
| J8 | 13 至 24 | 下排从左到右 | PA3 至 VDD1 |
| J9 | 25 至 36 | 右排从下到上 | PB12 至 VDD2 |
| J10 | 37 至 48 | 上排从右到左 | PA14 至 VDD3 |

每个物理脚都有一个排针位置。VBAT、VDDA、VDD1 至 VDD3 共用板上 3.3 V，**J7.1 不可另接电池或外部电源**。VSSA、VSS1 至 VSS3 共地。复位与调试、启动、UART、ADC、I²C 接口保持并联。PB2 同 BOOT1，PA9 和 PA10 同 TX 和 RX，PA13 和 PA14 同 SWDIO 和 SWCLK，PB6 和 PB7 同 SCL 和 SDA。使用这些端口前要考虑原接口的负载、上拉、下拉和启动电平，避免两个输出同时驱动同一网络。

```powershell
./banyu.ps1 kit --design cases/boardkit/core48-b1.toml --build
./banyu.ps1 kit --run native-replay/boardkit-_lmlc0uu '排针、丝印和复验'
```

第二条的目录指本机留存版本。重建时改用第一次命令输出的验收目录。评审页的「排针」视图支持按原理图网络、丝印和引脚编号检索，点选可定位两端，`pinout.csv` 列出实际孔位与丝印中心。坐标单位为 mm，原点在板框左上角，向右、向下为正。

本次由 Codex 编写输入、调整布局和处理检查失败。板语依据输入调用嘉立创完成库查询、原理图、布线、铺铜、检查、归档及重开。`[breakouts.源位号]` 每行用排针位号指定起始物理脚、节距 mm、文字偏移 mm 和字高 mil，适用于中心为原点、脚号连续、零度时首脚在左的单排通孔排针。竖排正偏移向右，横排正偏移向下。丝印取库中脚名的首个连字符前段并去掉下划线，重复或不完整即停止。`groundLinks` 的每项由两个地脚和起始铜层组成，用于在信号线布完后连接相应的地过孔或通孔。任何位置变更后都应重新构建并检查。

## 案例 03 · 加宽供电走线

用 [indicator.toml](indicator.toml) 从空工程生成独立基线。目标为仅将 AUX 从 0.30 mm 加宽到 0.45 mm，器件、网络、板框和其他网络走线保持不变。`$run` 指向刚才命令输出的 `run.json` 所在目录。多个构建同时存在时按完整目录选择。

```powershell
./banyu.ps1 kit --design cases/boardkit/indicator.toml --build
$run = Read-Host '输入刚生成的指示板验收目录'
./banyu.ps1 kit --run $run '审板'
./banyu.ps1 kit --run $run --rule-profile cases/boardkit/indicator-rules.toml
./banyu.ps1 kit --run $run --pair R11.2 LED1.1 --use optimize
./banyu.ps1 kit --run $run --changes cases/boardkit/widen.toml --nets AUX --use diff reroute
./banyu.ps1 kit --run $run --changes cases/boardkit/widen.toml --nets AUX --build
./banyu.ps1 kit --run $run --report
```

最后一条为指定版本重新导出本地评审页。要查看加宽版，传入该版的验收目录。重布只重新规划目标网络，随后在新原生工程重建全部数据、重铺铜并重开复验。预期 7 件、15 脚、5 网，AUX 的 4 段线为 0.45 mm，其他 10 段线和 4 个过孔保留。`retained` 记录保留数量。将 `--nets AUX` 改为 `--nets LOGIC` 应在进入编辑器前拒绝。改位号、引脚或孔径请完整重建。

### 用项目要求复核

`--rule-profile` 单独读取已验收的 `--run`。上例原板的 ERC 和严格 DRC 都为零，4 段 AUX 只有 0.30 mm，低于题设 0.45 mm。该条命令预期返回 1，打印建议及报告路径。将 `$run` 换为加宽版后复查同一份要求，应返回 0。此命令不调用模型、不写入原生工程。要执行改版，单独审核变更文件和授权范围。

[规则建议与实测](../../evidence/omp/toolchain/rule-advice.md)记录输入来源、允许字段和缺少证据时的行为。[STM32 线长对照样例](inlet-rules.toml)用于复核同题换边的代价，不能直接用作其他工程的线长上限。

## 已有工程布局

```powershell
$pcb = Read-Host '输入本机 .epcb2 路径'
./banyu.ps1 --pcb $pcb '查看布局'
./banyu.ps1 --pcb $pcb '预览 R4 向右移动 0.1 mm'
./banyu.ps1 --pcb $pcb '预览 C1 逆时针旋转 90 度'
./banyu.ps1 --pcb $pcb 'R4 向右移动 0.1 mm'
```

位号由当前工程决定。单个 `.epcb2` 可以读取和预览。完整单板单页目录工程才可生成写入方案。使用 `./banyu.ps1 --review 方案编号` 核对并确认，或用 `--reject` 拒绝。一次性确认绑定源文件与程序摘要。编辑器只改新副本，若位置冲突、越界或脱离旧铜线则停止。独立装配文字不会随器件移动。当前支持顶面器件、直线多边形板框与指定焊盘外形，外壳、插拔和丝印须人工复核。

## 工具范围

| 类别 | 工具 | 输入及限制 |
| --- | --- | --- |
| 工程 | `project`、`create`、`diff` | 查询规格或已验收版本。新建走 `--build`，对比用 `--changes` |
| 器件 | `search`、`datasheet`、`pinout` | `--keyword` 筛本地表。`--library C86735` 用新空工程查实际库。`--pdf` 加关键词检索可提取文字的本机 PDF |
| 原理图 | `parts`、`connect`、`sheet` | 读取器件、预期网络和分区。批量变更经完整校验后用 `--build` 生成原生图 |
| 电路分析 | `power`、`calculate`、`compatibility` | 电源预算、LED 限流及声明的电压范围。未作模拟电路仿真 |
| 布局 | `outline`、`layout`、`optimize` | 板框与禁布区、放置和焊盘、指定两脚靠近预览。优化指标为焊盘中心直距 |
| 布线 | `route`、`reroute`、`copper` | 建板时执行，已验收版本可读回。支持矩形双层、顶面贴装与通孔、矩形禁布和显式线宽 |
| 检查 | `rules`、`integrity`、`dfm`、`spacing` | ERC 与 8 组严格 DRC、走线几何、制造净距和封装间距。`--rule-profile` 在原生检查后核对项目要求，旧归档可按当前间距目标另查 |
| 交付 | `bom`、`gerber`、`recheck` | 物料、制造摘要及自动重开复验。`--run` 复查归档一致性，`--build` 实际启动编辑器 |

目录中的 25 项含查询、预览和执行阶段，读写权限不同。默认只读。可用 `--use` 一次串联多个可读项，报告在 `native-replay/kit-report-*/report.json`。已改规格不会沿用旧工程的检查结果。原有 X1 专项脚本另作回归，不重复计入。

## 检查装配间距

```powershell
./banyu.ps1 kit --run native-replay/boardkit-k8y1rxer --use spacing rules
./banyu.ps1 kit --run native-replay/boardkit-k8y1rxer --model deepseek '全面审板'
./banyu.ps1 --pcb (Get-ChildItem native-replay/boardkit-k8y1rxer/BanyuWish/pcb/*.epcb2).FullName '检查 U1 封装间距'
```

`spacing` 按原生第 48 层的闭合直线 `POLY` 或 `FILL` 检查二维净距，支持偏心原点与旋转。项目目标为普通封装之间 0.5 mm、指定 K78 模块到其他封装 2 mm、封装到其他焊盘或板边 0.25 mm。TOML 的 `[bodyGaps]` 可用精确封装名提高目标，如 `'PWRM-TH_K78XX-500R3' = 2.2`。规则见 [library.toml](../../tools/boardkit/library.toml)。间距不足或轮廓缺失返回非零退出码。圆形与椭圆焊盘按外接矩形保守估算。实物尺寸公差、立体配合和插拔空间仍需另查。

## 换一块板

复制任一 TOML 作为新设计。`size` 和板框左上角起算的坐标使用 mm，向右和向下为正。`devices` 填供应编号、厂商型号、原生封装、显示值和可选检索词。`parts` 依次填写器件键、引脚网络、X、Y 和角度。网络字符串按 1 脚起连续排列，`-` 表示空脚，非连续脚号使用字典。`sections` 覆盖每个器件一次，每区最多 9 件，超过 8 脚的器件单列一区。`rails` 的首三项为电压 V、上限 mA、外接或本级负载 mA。下级可追加上游网名与效率，1 表示线性稳压。`limits` 为明确声明的电压上下限。

`[[changes]]` 支持 `add`、`remove`、`replace`、`wire`、`place`、`width`。[批量变更示例](replace.toml)将 R11 换成指示板器件表中已有的 10 kΩ，再调整其位置。先核对预期电流约 0.3 mA。构建时再次核对实际 BOM 中的阻值。

```powershell
./banyu.ps1 kit --design cases/boardkit/indicator.toml --changes cases/boardkit/replace.toml --use diff calculate
./banyu.ps1 kit --design cases/boardkit/indicator.toml --changes cases/boardkit/replace.toml --build
```

[验收记录](../../evidence/omp/toolchain/README.md) · [工具工作单](../../tools/通用工具工作单.md) · [布局工作单](../../experiments/omp-base/PCB.md)

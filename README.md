# 板语 MCP · Banyu

**让 AI 助手读懂嘉立创 EDA 工程，找出改版中容易漏掉的错误。**

[下载 M14 Beta 1](https://github.com/duangx4/banyu-eda/releases/download/m14-beta.1/Banyu-MCP-M14-public-beta1.zip) · [快速开始](#快速开始) · [使用示例](#使用示例) · [系统架构](#系统架构) · [版本说明](https://github.com/duangx4/banyu-eda/releases/tag/m14-beta.1) · [反馈问题](https://github.com/duangx4/banyu-eda/issues)

板语是一个运行在本机的只读 MCP 服务。它把保存的原理图、PCB 和交付报告提供给你正在使用的 AI 助手。你可以用日常语言提问，再根据回答中的网络名、器件位号和走线 ID 回到工程里核对。

> **只要求把 5V 进线加宽，两份改版的 DRC 都是零，哪一份改错了？**

随包示例给出了两份候选工程。板语把它们与同一原版逐项比较，结果如下。

| 候选工程 | 实际改动 | 线宽变化 | 是否符合要求 |
| --- | --- | --- | --- |
| `copies/widen-5v` | `5V_IN` · `trace-5v-feed` | 6 → 10 mil | 符合 |
| `copies/wrong-5v` | `3V3_IN` · `trace-3v3-feed` | 6 → 10 mil | 改错支路，5V 进线未变 |

DRC 检查走线是否符合设计规则。要确认这次改动是否满足需求，还要核对**究竟改了哪条线**。

## 主要功能

板语把硬件审查中常见的问题定位到具体引脚、料号、焊盘和走线。下面这些检查可以直接交给 AI 助手。

| 专项检查 | 具体能查什么 |
| --- | --- |
| **指定网络改版** | 对照原版列出改动的走线 ID、网络和前后线宽，找出“线宽合规，却加宽了另一条支路”的情况。 |
| **接口与线束** | 逐针列出连接器的网络和同网器件，按你提供的针脚定义核对电源、地和信号顺序。 |
| **USB-C 受电** | 针对分立受电电路，结合 CC 引脚连接和声明的受电方式，提示电流能力还缺哪些依据。 |
| **双路供电预算** | 把 5 V、3.3 V 同时带载和板上自耗一起计算，列出输入电流余量，提示需要核实的工况。 |
| **稳压器选型** | 结合输入电压下限、负载和环境温度检查压差与温升风险，标出热估算的适用条件。 |
| **料号与封装匹配** | 区分同系列的 `TLV75533PDRVR`（DRV）和 `TLV75533PDBVR`（DBV），也可按完整料号与封装查 ST LD1117 的已收录组合。 |
| **PCB 工艺筛查** | 标出盘中孔、封装丝印和直角走线等需要复核的位置，方便回到 PCB 逐项确认。 |
| **布局与布线联合预演** | 平移器件时保留原走线，检查焊盘接触变化。再按新位置复算候选折线、通孔与异网铜的净距。 |
| **交付版本核验** | 对照工程指纹、文件摘要和允许改动范围，发现旧报告、交付缺件或改错支路。 |

电气检查依赖实际工况和已收录的器件资料。可在[使用手册](mcp/README.md)查看供电参数、封装查询和交付清单示例。

**公测范围**　板语读取已保存的工程，不写板、不运行自动布线。几何预演只能筛查风险，仍需在嘉立创 EDA 中执行原生检查并由工程师复核。

## 快速开始

以 Windows 上的 DeepSeek Harness 桌面版为例。试用合成工程无需安装嘉立创 EDA。其他支持 MCP stdio 的客户端可参考[手动配置](mcp/README.md#其他-stdio-客户端)。

### 1. 准备环境

- Windows x64、64 位 Python 3.12。首次安装需联网下载 Python 依赖。
- 启动一次 DeepSeek Harness 桌面版，随后退出。安装器会备份配置并注册板语。
- 下载 [Banyu-MCP-M14-public-beta1.zip](https://github.com/duangx4/banyu-eda/releases/download/m14-beta.1/Banyu-MCP-M14-public-beta1.zip)，保留原文件名，放入新建的空目录。GitHub 自动生成的 Source code 压缩包不能直接安装。

### 2. 安装并自检

在 ZIP 所在目录打开 PowerShell。若 Python 装在其他位置，请修改第一行。以下命令仅绑定随包示例目录。

```powershell
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
$zip = (Resolve-Path '.\Banyu-MCP-M14-public-beta1.zip').Path
$expected = '5bb82cac5707e97d841499b516eb84bb130c520f8bd3c944cee030f44d160ee6'
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected) { throw '校验失败，请重新下载' }

Expand-Archive -LiteralPath $zip -DestinationPath '.\trial'
$ws = (Resolve-Path '.\trial\examples\synthetic').Path
& $py -I -B -X utf8 $zip --install --profile desktop --workspace $ws
if ($LASTEXITCODE -ne 0) { throw '安装失败，请检查上方输出' }
& $py -I -B -X utf8 $zip --check --profile desktop --workspace $ws
```

自检应发现 **14 个只读工具、7 个示例工程**。重新打开 Harness，在新对话中试用下方示例。

<details>
<summary>找不到工具、工程数为零，或者想卸载？</summary>

- 找不到工具时，先确认安装和启动使用同一个 Harness profile，再重启客户端。
- 工程数为零时，检查 `$ws` 是否指向 `trial\examples\synthetic`，然后重跑安装和自检两步。
- 要移除注册，在同一 PowerShell 窗口执行下方命令并重启 Harness。安装文件、示例和配置备份会保留。

```powershell
& $py -I -B -X utf8 $zip --remove --profile desktop
```

更多说明见[切换、升级与移除](mcp/README.md#切换升级与移除)。

</details>

## 使用示例

把下面任意一段发给已连接板语的 AI 助手。可以在客户端的工具调用记录中核实它读取了哪些工程。

### 查连接器针脚

> 用板语打开 `copies/baseline`，逐针列出 J1 的网络，标明依据来自哪里。

预期得到 J1.1 → `5V_IN`、J1.2 → `3V3_IN`、J1.3 → `GND`。这些连接来自保存版网表，实物导通需要另测。

### 对比两份改版

> 只允许把顶层 5V 进线从 6 mil 加宽到 10 mil。请用板语分别打开 `copies/widen-5v` 和 `copies/wrong-5v`，每次以 `copies/baseline` 为原版调用 `banyu_changes`。列出变动的网络、走线 ID 和前后线宽。

预期复现页首对照表。第二份改动了 3.3V 支路。

### 核对交付清单

> 分别打开 `delivery/valid/project` 和 `delivery/wrong-branch/project`，用 `banyu_inspect_verification` 核对各自上一级目录里的 `manifest.json`。对比检查状态、未通过原因和制造批准字段。

两份合成报告都记录了零 DRC 错误。第一份返回 `consistent`，第二份在改动范围检查时返回 `unverified`。两份的 `fabricationApproved` 都是 `false`。

## 系统架构

模型根据问题决定查什么、提出何种方案。板语负责读取文件、计算几何和核对证据，再把结果交还模型解释。

```mermaid
flowchart TD
    U["用户提出问题或改版要求"] <--> A["AI 助手与 MCP 客户端"]
    A <-->|"MCP · stdio"| S["板语本地服务"]
    S --> W["工作区与工程绑定"]
    W --> P["原理图与 PCB 解析"]
    P --> Q["引脚、网络与几何预演"]
    P --> R["设计审查与版本差异"]
    P --> V["交付清单与报告核验"]
    F[("已保存的工程文件")] --> P
    E[("已有检查报告与清单")] --> V
    Q --> T["对象 ID、测量值、差异与待核项"]
    R --> T
    V --> T
    T --> S
```

| 源码入口 | 职责 |
| --- | --- |
| [stdio.py](mcp/src/banyu/stdio.py) · [reader.py](mcp/src/banyu/reader.py) | 注册工具、接收请求，组织查询与审查结果。 |
| [workspace](mcp/src/banyu/workspace) · [easyeda](mcp/src/banyu/easyeda) | 发现工程、绑定工作区中的副本，读取保存版对象。 |
| [schematic](mcp/src/banyu/schematic) · [pcb](mcp/src/banyu/pcb) | 解析网表，追踪路径，复算间距、平移和接触变化。 |
| [knowledge](mcp/src/banyu/knowledge) · [review](mcp/src/banyu/review) | 检查设计条件、资料冲突和工程差异。 |
| [verification](mcp/src/banyu/verification) | 将报告、交付文件和原版差异与当前工程对应起来。 |

## 数据与反馈

板语服务在本机运行。**MCP 客户端可能将工具结果发送给所选模型。** 公测请使用合成示例。处理自有工程前，请确认数据权限和客户端设置，只绑定获准使用的独立副本目录。

[提交问题](https://github.com/duangx4/banyu-eda/issues/new)时，请附上操作系统、Python 与客户端版本、复现步骤、预期结果和脱敏后的实际输出。请勿上传真实工程、密钥或完整日志。

## 项目资料

- [公测使用手册](mcp/README.md) · [示例工程](mcp/examples/synthetic) · [交付核验格式](mcp/docs/verification-format.md)
- [开发记录与早期实验](DEVELOPMENT.md) · [目标验收表](立项文案与目标验收表.md) · [赛事案例](cases/README.md)
- [第三方依赖与示例来源](mcp/THIRD-PARTY.md) · [PCB 参考资料](references/pcb/README.md)

本仓库尚未声明覆盖全部代码、工程和资料的统一许可证。复用前请核对相应文件及上游项目的授权条款。

#嘉立创EDA AI生态热身赛

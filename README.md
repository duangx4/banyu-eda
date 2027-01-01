# 板语 Banyu · AI 硬件设计与工程审查助手

[![M16 Beta 3](https://img.shields.io/badge/M16-Beta%203-2563eb)](https://github.com/duangx4/banyu-eda/releases/tag/m16-beta.3)
![Windows x64](https://img.shields.io/badge/Windows-x64-0078D4)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)
![MCP stdio](https://img.shields.io/badge/MCP-stdio-0f766e)

**从一句需求开始，让 AI 助手陪你在嘉立创 EDA 里设计第一块板，也能帮你改板、审板和复核交付。**

**B 站视频** · [板语 MCP：我给 AI 做了一套硬件设计工作流｜板语开发日志 #02](https://www.bilibili.com/video/BV1Y424zaEyu/)

[下载 M16 Beta 3](https://github.com/duangx4/banyu-eda/releases/download/m16-beta.3/Banyu-MCP-M16-public-beta3-cli.zip) · [SHA256SUMS-cli.txt](https://github.com/duangx4/banyu-eda/releases/download/m16-beta.3/SHA256SUMS-cli.txt) · [快速开始](#快速开始) · [核心能力](#核心能力) · [使用示例](#使用示例) · [系统架构](#系统架构) · [版本说明](https://github.com/duangx4/banyu-eda/releases/tag/m16-beta.3) · [反馈问题](https://github.com/duangx4/banyu-eda/issues)

## 快速开始

**第一次试用**可以直接用随包的 7 个示例工程，无需安装嘉立创 EDA。准备新建或修改真实工程时，再让助手[检查嘉立创 EDA 环境](#检查嘉立创-eda-环境)。

**已安装早期 Beta 3？** 如果原安装包以 `-beta3.zip` 结尾，请保留旧包，用本页的 `-beta3-cli.zip` 和 `SHA256SUMS-cli.txt` [升级并沿用原工作区](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/README.md#切换升级与移除)。重启客户端后即可使用新的检查引导。

### 复制一句话给 DSH 或 Codex

在 Windows x64 上，打开能联网、运行本机命令并配置 MCP 的 DeepSeek Harness（DSH）或 Codex，复制下面整句发送。首次安装需要 64 位 Python 3.12 和联网下载依赖。

```text
请从 https://github.com/duangx4/banyu-eda/releases/tag/m16-beta.3 下载附件 Banyu-MCP-M16-public-beta3-cli.zip 和 SHA256SUMS-cli.txt，校验通过后按包内 README 为当前客户端安装板语 MCP（DSH 用内置安装器，Codex 用独立 Python 3.12 环境配置 stdio），保留已有配置，只绑定随包 examples/synthetic 目录，完成自检并调用 banyu_list_projects 确认能列出 7 个示例工程，如需重启请提醒我。
```

安装后，发这句话确认板语已加载。

> 板语 MCP 加载成功了吗？请调用它列出示例工程，告诉我能不能用。

能列出 **7 个示例工程**，就可以[试试找出改错的支路](#对比两份改版)。如果提示需要重启，重启客户端后再问一次。

### 检查嘉立创 EDA 环境

首次新建或修改工程、换电脑或升级嘉立创 EDA 后，可以把下面这段话发给有本机终端权限的助手。板语提供检查步骤，由助手在你的电脑上执行。

```text
请调用板语的 banyu_design_guide(stage="cli")，按指南只读检查这台电脑。告诉我嘉立创 EDA 专业版的版本、官方 lceda-pro 的路径和版本、是否连上编辑器、版本是否匹配。查不到的项目请标明原因。不要安装软件、修改 PATH 或打开工程。
```

- **找不到 `lceda-pro`** 时，先核对安装目录。安装自检只查 PATH，可能漏掉已安装的程序。
- **能运行 CLI，但编辑器未连接** 时，检查 `lceda-pro doctor` 返回的 `value.connected`。如果为 `false`，即使 `ok=true` 也要等连接后再确认版本是否匹配。离线审查仍可继续。

[查看 GitHub Release](https://github.com/duangx4/banyu-eda/releases/tag/m16-beta.3) · [其他 stdio 客户端](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/README.md#其他-stdio-客户端) · [试用示例](#使用示例)

<details>
<summary>手动安装 · DeepSeek Harness 桌面版（PowerShell）</summary>

### 1. 准备环境

- Windows x64、64 位 Python 3.12。首次安装需联网下载 Python 依赖。
- 启动一次 DeepSeek Harness 桌面版，随后退出。安装器会备份配置并注册板语。
- 下载 [Banyu-MCP-M16-public-beta3-cli.zip](https://github.com/duangx4/banyu-eda/releases/download/m16-beta.3/Banyu-MCP-M16-public-beta3-cli.zip) 和 [SHA256SUMS-cli.txt](https://github.com/duangx4/banyu-eda/releases/download/m16-beta.3/SHA256SUMS-cli.txt)，保留原文件名，放入新建的空目录。GitHub 自动生成的 Source code 压缩包不能直接安装。

### 2. 安装并自检

在 ZIP 所在目录打开 PowerShell。下方命令会先校验 Beta 3 安装包的 SHA-256。若 Python 装在其他位置，请修改第一行。以下命令仅绑定随包示例目录。

```powershell
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
$zip = (Resolve-Path '.\Banyu-MCP-M16-public-beta3-cli.zip').Path
$expected = 'ca969e6f8ef4385f76048a88c78f9c5c97459464f9aefb54a6195da946e3ca29'
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected) { throw '校验失败，请重新下载' }

Expand-Archive -LiteralPath $zip -DestinationPath '.\trial' -ErrorAction Stop
$ws = (Resolve-Path '.\trial\examples\synthetic').Path
& $py -I -B -X utf8 $zip --install --profile desktop --workspace $ws
if ($LASTEXITCODE -ne 0) { throw '安装失败，请检查上方输出' }
& $py -I -B -X utf8 $zip --check --profile desktop --workspace $ws
if ($LASTEXITCODE -ne 0) { throw '自检失败，请检查上方输出' }
```

自检应发现 **15 个只读工具、7 个示例工程**。重新打开 Harness，在新对话中试用下方示例。

</details>

<details>
<summary>找不到工具、工程数为零，或者想卸载？</summary>

- 找不到工具时，先确认安装和启动使用同一个 Harness profile，再重启客户端。
- 工程数为零时，检查 `$ws` 是否指向 `trial\examples\synthetic`，然后重跑安装和自检两步。
- 要移除注册，在同一 PowerShell 窗口执行下方命令并重启 Harness。安装文件、示例和配置备份会保留。

```powershell
& $py -I -B -X utf8 $zip --remove --profile desktop
```

从旧版升级时，请保留旧 ZIP 和原工作区路径，方便回退。旧版 v1 原生预览记录缺少工程摘要，需要重新导出。更多说明见[切换、升级与移除](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/README.md#切换升级与移除)。

</details>

## Beta 3 新增功能

| 你想知道什么 | 板语怎么查 | 结果怎么看 |
| --- | --- | --- |
| 这台电脑能操作嘉立创 EDA 吗？ | [引导助手检查本机环境](#检查嘉立创-eda-环境)，核对专业版与官方 CLI。 | 分开报告安装版本、CLI 路径、连接状态和版本匹配情况。 |
| 多页原理图里，哪一页需要改？ | 在同一块板上逐页检查分区、标题和器件归属，支持 1 至 32 页。 | 按页列出问题，不判断跨页电气连接是否正确。 |
| 只移器件，还是连走线一起改？ | 在同一版 PCB 上一次预演最多 6 个方案，比较间距、路径和接触变化。 | 只比较几何差异，不写入工程，也不自动选出最优方案。 |
| 修好一处后，其他地方变差了吗？ | 对照最多两个历史版本，复查哪些问题已消失、哪些仍在、哪些是新增的。 | 只比较能定位的几何问题，改动范围另用 `banyu_changes` 核对。 |
| BOM 里的选装件都要贴吗？ | 按位号对照原理图标注和 PCB 同网引脚。 | 列入 BOM 不等于已经贴装，需核对对应版本的贴装表。 |
| 走线分叉后还剩多长？下方的地铜连续吗？ | 结合同版 Gerber 和钻孔数据，分段查看支路长度、参考地缺口和扣除孔后的铜区。 | 地铜覆盖是几何证据，不能证明实际回流或阻抗。 |

[试一试：比较两种改法](#比较两种改法) · [查看这版的完整源码](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a)

## 从零建板到工程交付

```mermaid
flowchart LR
    A["需求与约束"] --> B["方案与选型"]
    B --> C["原理图"]
    C --> D["PCB 布局布线"]
    D --> E["检查与复核"]
    E -->|修正| D
    E -->|通过| F["可编辑工程与 BOM"]
```

| 你想做什么 | 可以这样问 AI 助手 |
| --- | --- |
| **从零建板** | “帮我设计一块 5 V 供电的呼吸灯板。先确认接口和尺寸，再给出器件选型、原理图方案和验证步骤。” |
| **已有工程改版** | “只加宽 5 V 进线，保持接口位置不变。先预演，再对比改版前后的实际变化。” |
| **专业工程审查** | “两份报告都显示零错误，帮我查查哪份工程改错了支路。” |

**当前公测版提供只读 MCP 服务。** 板语为 AI 助手提供设计指导、工程查询、几何预演与交付核验。创建或修改工程需要另装嘉立创 EDA 专业版，并授权助手通过官方 CLI 在隔离副本中执行。[指定案例已跑通设计与交付流程](DEVELOPMENT.md#早期原型与工程实验)，独立模型在陌生工程上自主完成全流程仍待验证。

**首次试用**　[下载 ZIP](https://github.com/duangx4/banyu-eda/releases/download/m16-beta.3/Banyu-MCP-M16-public-beta3-cli.zip) → [安装并自检](#快速开始) → [让助手找出改错的支路](#对比两份改版)。随包提供 7 个合成工程，无需安装嘉立创 EDA。

## 改版审查实例

> 只允许把顶层 5V 进线从 6 mil 加宽到 10 mil。请找出不符合要求的版本，告诉我具体改了哪里。

下表来自[随包合成案例](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/examples/synthetic)。前两列可通过工程差异查询复核，后两列来自对应交付清单的核验。

| 候选工程 | 实际变化 | 合成 DRC 记录 | 板语交付核验 |
| --- | --- | --- | --- |
| [widen-5v](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/examples/synthetic/copies/widen-5v) | `5V_IN` · `trace-5v-feed` 从 6 加宽到 10 mil | 0 错误 | `consistent` · 符合要求 |
| [wrong-5v](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/examples/synthetic/copies/wrong-5v) | `3V3_IN` · `trace-3v3-feed` 从 6 加宽到 10 mil | 0 错误 | `unverified` · 改错支路 |

第二版的 5V 进线仍为 6 mil。工程师可以直接按 `trace-3v3-feed` 定位误改对象，再检查原本指定的 `trace-5v-feed`。两份结果的 `fabricationApproved` 均为 `false`。

## 核心能力

![板语只读公测支持查询引脚与网络、对比改版范围、预演布局布线、核对交付清单](docs/banyu-capabilities.svg)

**15 个只读工具**可以组合使用。需要核对 PCB 实际制造笔画时，可用[独立导出脚本](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/tools/export_preview.py)通过官方 CLI 在临时副本上导出同版 Gerber，再让助手读取导出结果。

<details>
<summary>展开专项检查清单 · 公测范围与限制</summary>

| 领域 | 可核对的内容 | 支持范围 |
| --- | --- | --- |
| 工程与接口 | 工程绑定、器件与焊盘、引脚网络、同网连接、线束针序 | 公测可用 · 针序需提供约定 |
| 改版对比 | 走线 ID、网络、层、线宽、过孔与铜区变化 | 公测可用 · 需原版与候选版 |
| USB-C 受电 | CC 连接、受电路径、电流能力依据 | 部分支持 · 取决于受电方式 |
| 供电与散热 | 双路带载、自耗、路径压降、稳压余量、功耗与温升估算 | 部分支持 · 需负载与环境参数 |
| 料号与封装 | TLV75533 的 DRV / DBV 区分、ST LD1117 封装匹配 | 部分支持 · 限已收录组合 |
| PCB 视觉预览 | 保存版整板和局部图、上下层丝印与开窗相对位置 | 公测可用 · 保存版为几何近似，原生笔画须独立导出复核 |
| 原理图排版 | 独立功能框、编号中文标题、器件归属与文字遮挡候选 | 公测可用 · 文字避让须看同版整页和局部图 |
| PCB 工艺 | 盘中孔、邻件丝印压焊盘、同层直角走线 | 部分支持 · 限可解析几何 |
| 布局与布线 | 多器件平移、接触变化、折线与通孔净距、候选间冲突 | 部分支持 · 仅预演，部分距离为保守估计 |
| 交付复核 | 工程指纹、文件摘要、报告版本、允许改动范围 | 公测可用 · 需对应清单和证据 |

**仅开发验证** · 局部移件、跨层重布及保存重开复验已在指定副本做过分项实验。公测 MCP 不写板。独立模型自主完成整板设计仍待验证。

</details>

预演无法替代原生 DRC 或制造审核。参数与示例见[使用手册](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/README.md)。

## 使用示例

把下面任意一段发给已连接板语的 AI 助手。可以在客户端的工具调用记录中核实它读取了哪些工程。

### 比较两种改法

> 打开 `copies/baseline`，按随包 README 的“同版布局与布线比较”示例，用当前工程和 PCB 的摘要调用 `banyu_pcb_context`。比较只把 R1 右移 3 mil 和同时改走 5 V 进线这两种方案。列出间距、路径和接触关系的变化，说明哪些还不能判断。不要改动文件。

[示例参数](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/README.md#同版布局与布线比较)里的 `move` 和 `joint` 应分别返回 `geometry_only`，表示完成几何预演，没有写板或执行原生 DRC。

要复查**已保存**的改版，先打开新版，再用 `banyu_design_review` 的 `history` 参数传入一到两个旧版工程的工作区相对路径，按时间从早到晚排列，不包含当前版。

### 预览与排版审查

**试用 PCB 预览**。将工作区绑定到随包的 `examples/synthetic` 后，发送下面这段话。

> 打开 copies/baseline，调用 banyu_pcb_preview 给我看顶面整板 PNG，再放大 J1 附近。根据图中实际可见的内容说明哪些地方需要复核。缺少文字或图层时请直接指出。

**审查自己的原理图**。先将获准使用的图纸副本放在独立工作区，把下面的路径换成实际相对路径。

> 用 banyu_design_review 的 sheet 参数读取 sch/P1.esch2。列出没有归框或同时属于多个区的器件，检查每个区左上角的编号中文标题。告诉我 layoutBlocked 的值，把确定的问题和需要看图确认的文字遮挡分开列出。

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
| [stdio.py](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/stdio.py) · [reader.py](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/reader.py) | 注册工具、接收请求，组织查询与审查结果。 |
| [workspace](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/workspace) · [easyeda](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/easyeda) | 发现工程、绑定工作区中的副本，读取保存版对象。 |
| [schematic](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/schematic) · [pcb](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/pcb) | 解析网表，追踪路径，复算间距、平移和接触变化。 |
| [knowledge](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/knowledge) · [review](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/review) | 检查设计条件、资料冲突和工程差异。 |
| [verification](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/src/banyu/verification) | 将报告、交付文件和原版差异与当前工程对应起来。 |

## 数据与反馈

板语服务在本机运行。**MCP 客户端可能将工具结果发送给所选模型。** 公测请使用合成示例。处理自有工程前，请确认数据权限和客户端设置，只绑定获准使用的独立副本目录。

[提交问题](https://github.com/duangx4/banyu-eda/issues/new)时，请附上操作系统、Python 与客户端版本、复现步骤、预期结果和脱敏后的实际输出。请勿上传真实工程、密钥或完整日志。

## 验证范围

在 Windows x64、Python 3.12.12 的隔离环境中，Beta 3 已通过安装、重复注册、`--check`、依赖检查、运行快照、七组回归和移除注册，识别到 15 个只读工具与 7 个合成工程。已通过安装后的 stdio 服务验证三个随包示例，复核改错支路时返回 `unverified`。发布附件已回下载校验。

真实 Harness 桌面交互、其他用户设备、独立模型自主交付和实物效果仍待验证。装配证据不足时不会认定已贴装；几何预演不能替代原生 ERC、DRC 或制造审核。

## 项目资料

- [公测使用手册](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/README.md) · [示例工程](https://github.com/duangx4/banyu-eda/tree/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/examples/synthetic) · [交付核验格式](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/docs/verification-format.md)
- [开发记录与早期实验](DEVELOPMENT.md) · [目标验收表](立项文案与目标验收表.md) · [赛事案例](cases/README.md)
- [第三方依赖与示例来源](https://github.com/duangx4/banyu-eda/blob/df9d6b7db0346b5639a372bb8218f26c75f0b82a/mcp/THIRD-PARTY.md) · [PCB 参考资料](references/pcb/README.md)

本仓库尚未声明覆盖全部代码、工程和资料的统一许可证。复用前请核对相应文件及上游项目的授权条款。

#嘉立创EDA AI生态热身赛

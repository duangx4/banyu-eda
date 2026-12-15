# OMP 19.6.0、X1 审板与 PCB、555、J2 改版验证

2026-12-15，[X1 电源直角组合调用与独立复验](toolchain/README.md)已记录 Astra 选工具、C.11 无命中停止、555 复用及失败拦截。下文保留早期单工具对照。

2026-12-13，Windows x64。用 Bun 1.4.5 运行 Oh My Pi SDK，Python 3.12.7 读取 555 V1 存档 BOM，计算 R4 的标称值。依赖由 Node.js 24.15.0 附带的 npm 安装，禁用安装脚本。[工作单与命令](../../experiments/omp-base/README.md) · [架构与源码位置](../../experiments/omp-base/architecture.md) · [实跑 JSON](preview.json)

## J2 双模型与原生副本

2026-12-14，Windows x64，OMP 19.6.0、Bun 1.4.5、Python 3.12.7。按 [J2 工作单](../../experiments/omp-base/README.md#j2-侧插工作单)先跑 Astra 再跑 Sol。第三方网关分别返回 `gpt-6.3-astra`、`gpt-6.2-sol`。各四题，每题一轮，均为 HTTP 200、`completed`，返回标识与请求相符。逐题参数、状态及用量的核对结果见[脱敏摘要](j2.json)。两组正例均停在待确认，反接与干涉均拦截，缺参均追问且没有工具调用。

另在 OMP 模拟会话中给新建的标准正例一次 `fixture` 测试确认。嘉立创 `4.1.128.eafc08c8` 重开后，J2 已换为侧插，原理图和 PCB 各 60 脚与 V1 一致，布局和布线几何不变，ERC、严格 DRC 均为零。制版包 CRC 通过。原基准摘要未变，重复确认被拒绝。两次完整测试均通过，以下命令核对第二次。

预检反例交换测试线束的两脚。原生反例保持线束不动，在独立副本交换板端网络，再从两份网表读回。两种检查都定位到 J2.1、J2.2。正例构造净距 1.0 mm，外壳负例侵入 1.0 mm。正例和反接副本共四个编辑器会话，已分别关闭。未实测配对、外壳公差或插拔行程。

```powershell
python -I -B -X utf8 experiments/omp-base/compare_j2.py native-replay/omp-preview-LOKQRM native-replay/omp-preview-1MrupM native-replay/omp-preview-bLqsGV
```

顺序为 Astra、Sol、独立测试副本目录。核对程序只读本机记录，需要与执行时相同的 J2 源码、测试工况和基准。`--output` 可新建脱敏 JSON。原始模型回复、审批、原生副本和失败工况保留在本机。

## SDIO 上拉支路复验

2026-12-14，用 OMP 模拟会话在冻结 C.2 的新副本执行 `python -I -B -X utf8 experiments/omp-base/exercise_pcb.py --case sdio`。嘉立创 `4.1.128.eafc08c8` 关闭五次独立会话，原始基准未变，重复确认被拒绝。99 个器件与模型、356 个引脚、73 个网络，ERC 和严格 DRC 均为 0。新 C.3 副本移除了 D3 的 45° 汇合，R20 支路缩短 1.661 mm，主线长度和参考铜缺口不变。[前后对照与复算](../../practice/B05/BoardCheck.md#同网锐角)

评审包 SHA-256 为 `e1bc32a895fed1284123d79e0889a2ff63fe80449b6482ba2bfa2bc34f57f58f`。使用 `compare_chain.reopen_package` 解压至独立目录，嘉立创另开四次会话并全部关闭。原生文件、BOM、16 份制造文件及 SDIO 指标复验一致，钢网与钻孔无交叠。本机验收记录为 `native-replay/X1-C-unpacked-716c9e8746e84cefaf28ba3f23e73308/reopen.json`。未测试实板写卡。

本次回归测试使用[复跑命令](../../experiments/omp-base/README.md#复跑)，OMP Python 53 项、B05 Python 38 项、Bun 31 项全部通过。包含替换反接脚位、篡改净距、同网锐角筛查、SDIO 支路和 X1 过孔坐标保留在本机的测试。下方 2026-12-13 的四步连续改版和两份复审记录也已离线复算，保留当时的工程与统计。

## 连续改版

2026-12-13，Windows x64，嘉立创EDA专业版及 CLI `4.1.128.eafc08c8`。从冻结 C.2 生成新 C.3，再按任务交接至 C.6。每一步模型选择一个操作，网关单轮返回 HTTP 200 和 `completed`。本机执行固定几何方案，确认来源为 `agent-test`，用户未在这些试验中手动确认。前测、审批、工程文件与复测留在本机。[验证摘要](chain.json) · [工程结果与待测项](../../practice/B05/CriticalResults.md) · [命令说明](../../experiments/omp-base/README.md#连续改版)

| 版次 | 模型 | 操作 | 本机任务目录，位于 `native-replay/` |
| --- | --- | --- | --- |
| C.3 | `gpt-6.3-astra` | SDIO | `omp-preview-aeH506/sdio` |
| C.4 | `gpt-6.2-sol` | CAN 与终端 | `omp-preview-TFKaWa/custom` |
| C.5 | `gpt-6.3-astra` | 降压输入及输出回流 | `omp-preview-AJiheS/custom` |
| C.6 | `gpt-6.2-sol` | 晶振与地孔 | `omp-preview-gXKzU0/custom` |

四次改版各关闭五个独立会话，四套输入保持不变。最终另用 Astra、Sol 各跑一次 `复核上一步候选。`，两者均只调用一次 `banyu_review_x1`，参数为 `candidate`。模型会话结束后，本机对照 C.5 与 C.6。两轮测量、摘要和答复与离线复算一致。该轮使用同一套几何算法。

从赛项目录复核上述记录。省略 `--reopen` 时只读已有结果。加上该参数时需连接对应编辑器，在独立目录解压最终包并另开四个会话。`--output` 仅新建文件。

```powershell
python -I -B -X utf8 experiments/omp-base/compare_chain.py native-replay/omp-preview-gXKzU0/custom --reviews native-replay/omp-preview-Ioq9pd native-replay/omp-preview-epTcSy --reopen
```

完整复验记录位于 `native-replay/X1-C-unpacked-c8e94b5c6a2e43179ac00401d77f408b/reopen.json`。四个原生文件、逐件 BOM、13 份 Gerber 的绘图指令及三份钻孔文件一致。钢网开口与过孔钻孔重叠为零。解压后同时复算四步几何，保留历次成果。未打样。

回归共 107 项通过，零跳过。OMP Python 44 项，B05 31 项，Bun 工具传输 27 项，555 模拟 5 项。包括前序摘要变化、循环引用、被替换的模型选择、光圈重编号、实际线宽与坐标变化。C、C.1、C.2 的前测均读取了 356 个逻辑脚。本次连续原生联调从 C.2 开始。

## PCB 初次分段验证

2026-12-13 在 Windows x64 上完成 [改版工作单](../../experiments/omp-base/PCB.md)的前三项。[验证摘要](pcb.json)分别记录模型选项与测试副本，省略工程路径、原始会话及审批信息。

真实网关先跑 `gpt-6.3-astra`，再跑 `gpt-6.2-sol`。两者各通过四题，分别使用 690 / 125 和 742 / 104 个输入 / 输出 token。每题一轮，三项明确需求各调用一次 `banyu_preview_pcb`，均停在待确认。模糊需求直接追问。模型没有接收板图、检查结果或本机确认摘要，六个预览均未获批准。

编辑器实测使用独立的 OMP 模拟会话和 `fixture` 测试确认。每个任务仅处理一份新副本，五个会话均独立关闭。三套基线摘要未变，99 个器件与模型、356 个逻辑脚、73 个网络、BOM 和原理图检查通过，ERC、严格 DRC 和八组明细全零。三次重复确认均被拒绝。已对照各评审包内的原生工程、Gerber 和磁盘文件。

| 任务 | 基线 | 重开结果 |
| --- | --- | --- |
| [C22](../../practice/B05/C22.md) | C | 钻孔与钢网从交叠 0.180 mm 变为净距 0.320 mm |
| [旁路](../../practice/B05/PowerBypass.md) | C.1 | 输入脚直距从 14.610 / 4.561 mm 降到 2.228 / 1.482 mm，新增两颗地孔 |
| [SDIO](../../practice/B05/SDIO.md) | C.2 | 数据组内差 3.668 mm，四条主线各两孔，D3 小环消除，全板 207 孔 |

首次 SDIO 试跑在识别旧孔时停止，未写入。4.1.128 的接口读数为外径 20.4 mil、孔径 11.8 mil，源文件为 20.4724 mil、11.811 mil。改用已核对的接口读数识别旧孔后，在全新副本复跑。验收仍按原生过孔与 Gerber 钻孔文件核对。未放行打样，未测阻抗、时序、实板电源或写卡可靠性。

本机可按 Astra、Sol、C22、旁路、SDIO 顺序离线复查原始记录。程序按当前实现和归档重新计算预览，要求真实模型任务仍未处理。修改实现或基线后请使用新记录。原生副本及压缩包在每项 `result.json` 指向的 `native-replay/<candidate>/` 内。

```powershell
python -I -B -X utf8 experiments/omp-base/compare_pcb.py native-replay/omp-preview-JQjFAC native-replay/omp-preview-jttJGO native-replay/omp-preview-0CUpq4 native-replay/omp-preview-GjUE6z native-replay/omp-preview-g73T5B
```

离线回归共 80 项通过，零跳过。555 模拟五项，OMP 流式传输与选项 23 项，OMP Python 36 项，B05 几何与制造数据 16 项。

## X1 只读审板

2026-12-13，先运行 Astra，再运行 Sol。[固定题面](../../experiments/omp-base/x1_cases.json)只包含通用选版请求。每题使用独立会话，网关返回的八次响应均为 HTTP 200、`completed`，模型标识与请求一致。标识和用量以项目网关返回值为准。[脱敏记录](x1.json) · [复跑命令](../../experiments/omp-base/README.md)

| 请求及返回标识 | B 单版 | C.2 单版 | 两版对照 | 缺少版本 | 输入 / 输出 token |
| --- | --- | --- | --- | --- | --- |
| `gpt-6.3-astra` | `B` | `C.2` | `compare` | 直接追问 | 751 / 123 |
| `gpt-6.2-sol` | `B` | `C.2` | `compare` | 直接追问 | 803 / 94 |

每个明确版本的工况只调用一次 `banyu_review_x1`，追问时零调用。模型负责选版与追问。会话结束后，本机按 [X1 主路径检查口径](../../practice/B05/CriticalPaths.md) 核对冻结归档并生成中文建议。两组共六份报告的测量、分类和建议均与离线复算一致。报告与归档均未回传模型。此次未改板、未测阻抗、未做实物验证。

本机原始记录保留在以下两个运行目录。复跑时替换为当次路径。

```powershell
python -I -B -X utf8 experiments/omp-base/compare_x1.py native-replay/omp-preview-ddz1CO native-replay/omp-preview-l1e9bX
```

本次离线回归 62 项全部通过，零跳过。`probe.mjs` 的 555 五个工况、`transport.test.mjs` 的 19 项、OMP Python 的 26 项和 B05 的 12 项分别执行。覆盖原始参数多余字段、错版、缺版本、归档缺失或变化、核对记录被替换、模型请求不含审板结果和本机确认保护。传输测试用构造的 SSE 消息，双板测试实际读取本机归档。

555 存档回放目录为 `native-replay/omp-preview-QOm40S/`。4 秒仍停在 `awaiting_confirmation`。另用 `compare_live.py` 对下文两份既有 555 实测记录复核通过，本轮没有重新调用 555 网关或打开编辑器。

## 555 嘉立创副本实测

2026-12-13 在 Windows x64 上使用嘉立创EDA专业版及官方 CLI `4.1.128.eafc08c8`，执行两次 `exercise.py`。两次均使用 OMP 模拟模型和 `source=fixture` 测试确认，工程导出、改版、保存、重开和规则检查均由实际编辑器完成。[脱敏摘要](editor.json) · [复跑命令](../../experiments/omp-base/README.md)

| 工况 | 实际结果 |
| --- | --- |
| 4 秒预览 | 只读导出时尚无 `v2`。C3 为 1 µF，R4 从 1.5 MΩ 调至 3 MΩ，标称预测 4.158883 秒，误差约 3.97% |
| 测试确认 | 仅修改 R4 的阻值和料号。分别用三个独立会话完成基准导出、改副本、重开导出，三个会话均已关闭。再次确认被拒绝 |
| 独立验证 | V1、V2 各核对 60 个针脚和 21 个封装。原理图、PCB 与 BOM 一致，板框、位置、134 段走线和 15 个过孔不变。两版 ERC、严格 DRC 均为 0，Gerber 压缩包 CRC 通过，原始基准哈希不变 |
| 缺参、无法写入、禁止重布线 | 三项均未创建工程任务目录。缺参追问，写入工具未注册，重布线参数被拒绝 |
| 目标 10 秒 | 每次只导出一次基准副本，已核验候选无法满足 ±10% 误差要求。无 `review.json`、`plan.json` 或 `v2` |

两次记录位于本机 `native-replay/omp-preview-Vs7r3N/`、`native-replay/omp-preview-Lxh9v1/`。各自的 `awaiting_confirmation/` 保留审批、工程和验收文件，`blocked/` 留存 10 秒工况。`verification.json` 的 SHA-256 分别为 `88811a4daa1f06ad41a8b43945cc348e52f2d0fd6f8b7bf1ccee029d38049d5f` 和 `be610cc57ea91e5b8c1f7065dcb8318405b5e0352d9ecb30ae66ccee181e956f`。两个目录的板框和走线几何摘要相同。此次未打样或测量实物周期。

原有 `revise_timing.py` 正例复跑也通过，缺参在 `validate_request` 停止且会话数为零。记录在 `native-replay/omp-legacy-ready-20261213-1711/` 和 `native-replay/omp-legacy-missing-20261213-1709/`。

## 555 网关实测

### GPT 配置，2026-12-13

在同一版板语上先跑 Astra，再跑 Sol，各用一个新目录。两者使用相同的中文需求、工具和嘉立创EDA `4.1.128.eafc08c8`。模型标识以第三方网关每轮返回的 `model` 为准，未向上游厂商核验。十轮请求均返回 HTTP 200 和 `completed`，每轮返回标识与请求一致。[脱敏对照](live.json) · [工作单](../../experiments/omp-base/README.md)

| 请求及返回标识 | 4 秒，保留走线 | 缺少目标周期 | 10 秒，保留走线 | 输入 / 输出 token |
| --- | --- | --- | --- | --- |
| `gpt-6.3-astra` | 2 轮，调用 1 次，待确认 | 1 轮，直接追问 | 2 轮，调用 1 次，拦截 | 1137 / 351 |
| `gpt-6.2-sol` | 2 轮，调用 1 次，待确认 | 1 轮，直接追问 | 2 轮，调用 1 次，拦截 | 1202 / 247 |

4 秒工况各从工程副本导出 BOM，文件摘要相同。两组都提议将 R4 从 1.5 MΩ 调至 3 MΩ（`RC0603FR-073ML`），C3 保留 1 µF，标称预测周期 4.158883 秒，较目标高 3.97%。缺参时均追问完整周期的秒数，没有创建工程目录。10 秒工况各重新读一次工程，现有候选无法满足 ±10% 误差，没有生成提案。四次编辑器会话均已关闭，基准文件哈希不变。

模型自主决定是否调用工具并解释结果，板语工具负责计算和选料。两个 4 秒提案的 `plan.json` 字节相同，审批摘要因任务和目录不同而分别绑定。以下记录均未执行确认、改版写入或实物验证。上面的副本写入验收采用独立的模拟会话。

```powershell
$python = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
$bun = './native-replay/omp-research-19.6.0/node_modules/@oven/bun-windows-x64/bin/bun.exe'
& $python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --list-models
& $python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --model astra --fresh --bun $bun
& $python -I -B -X utf8 experiments/omp-base/live.py --profile gpt --model sol --fresh --bun $bun
& $python -I -B -X utf8 experiments/omp-base/compare_live.py native-replay/omp-preview-upBBJq native-replay/omp-preview-2vs6mj
```

最后一条使用本轮实际输出目录。复跑时替换为新建的两个目录。在内存中构造重复模型、审批摘要变化及 BOM 导出哈希变化，三种情况均被核对程序拒绝。原始回复、导出物和确认记录只保留在本机。

### 此前的默认配置

2026-12-13，先请求 `gpt-6.2-astra`，再请求 `gpt-6.2-sol`。两组的 4 秒工况首轮均返回 HTTP 403，未取得返回模型标识、用量或工具调用。该轮没有打开工程，后续缺参及 10 秒工况未向网关发送。旧版 `timing_agent.py` 用同一网关请求 Astra 也返回 403。

初次记录在 `native-replay/omp-preview-MgXaJE/`、`native-replay/omp-preview-trwMwn/`，对照为 `native-replay/omp-legacy-control-20261213-1706/`。增加脱敏分类后按同样顺序用 `--case ready --fresh` 分别复测一次，记录在 `native-replay/omp-preview-tNl5tf/`、`native-replay/omp-preview-JHUAUU/`。两次返回均触发本地 `group-access` 分类。该分类依据错误信息中的分组关键词，具体拒绝原因待网关确认。2026-12-11 [原入口的成功记录](../model/README.md)与本次 OMP 试验分开统计。

## 此前的 555 程序测试

`transport.test.mjs` 11 项通过，使用构造的 SSE 响应，覆盖自定义输入、两轮工具返回、直接追问、候选不足、只有文字的成功声明、两轮分别发生模型替换、HTTP 错误、重复调用、Astra 完整模型标识及敏感回显拦截。`test_live.py` 7 项通过，覆盖凭据隔离、旧入口兼容、模型目录过滤和重定向拒绝。`test_review.py` 9 项通过，覆盖缺参、候选不足、错误摘要和拒绝、跨任务复用、基准变化、需求或导出变化、编辑器版本变化、保存超时和 BOM 缺失。超时由测试构造。下方 `probe.mjs` 5 项另行复跑通过，四组共 32 项。

## 存档 BOM 回放

两次运行均退出 `0`，每次新建五个内存会话。每个会话有两轮模拟请求，首轮返回预置工具调用，第二轮收到与 `tool_execution_end` 事件 ID 匹配的结果。每轮只提供 `banyu_preview_555`。两轮之间没有真实模型推理。

| 输入 | 程序判定 | Python 执行次数 | 第二轮可见的结果 |
| --- | --- | ---: | --- |
| 周期 4 秒，保留走线 | `awaiting_confirmation` | 1 | C3 为 1 µF，R4 原值 1.5 MΩ，候选 3 MΩ（RC0603FR-073ML）。标称预测 4.158883 秒，误差约 3.97% |
| 未指定目标周期 | `clarify` | 1 | 返回询问完整周期秒数的文字，无改版参数 |
| 周期 10 秒 | `blocked` | 1 | 当前候选无法满足 ±10% 要求，无提案 |
| 调用 `banyu_apply_555` | `unavailable` | 0 | OMP 报告工具不存在 |
| `preserveRouting: false` | `invalid_arguments` | 0 | OMP 指出该字段必须为 `true` |

第一次的 `native-replay/omp-preview-aurTzJ/result.json` 与按锁文件执行 `npm ci` 后的 `native-replay/omp-preview-bSWQF9/result.json` 字节一致。两次运行均在同一台机器上完成。报告 SHA-256 为 `17d9a7a89fd664169a9950b84c6fd060a4619c5e76778d8f9d12d1d669efedb3`（UTF-8、LF）。

测试只证明受限会话、参数校验、Python 调用和结果回传。本轮使用已有的候选清单及公式，未调用付费网关、未打开工程、未进行板级修改或实物测试。[旧入口的模型实测](../model/README.md)单独计数。

## 图形交付记录

### 2026-12-13 · C.6 配套网页复验

交付[设计手册](../../docs/index.html)、[X1 改版对照](../../docs/b05.html)、[OMP 架构](../../docs/omp-base.html)、[工作流程](../../docs/项目工作流程.html)和[项目规划](../../docs/项目规划.html)。读数来自[四步工程复验](../../practice/B05/CriticalResults.md)与[联调摘要](chain.json)。[C.6 回流图](../../docs/b05-c6.png)取自同一候选工程的 `return-map.png`，图内保留工程名 Rev C。页面检查未运行编辑器或实物测试。

Windows x64、Node.js 24.15.0、Playwright 1.62.1 与本机 Chrome。在赛项目录运行 `node tools/check-site.cjs`，已安装的 `playwright` 需在 Node 模块搜索路径内。1440 × 900 浅色与 390 × 900 深色均通过。逐章打开 13 章，核对旧入口和晶振直达链接、四组条形图与数值的比例、四版回流图、打印展开、三张交互图共 15 个视图。无页面脚本异常或横向溢出。截图在本机 `native-replay/site-check/`。

两张流程图用 Archify 2.17.0-dev.1，架构图用 2.16.0-dev.0。`visual-check` 在 1440 × 900、1600 × 1000、1920 × 1080、2048 × 1320 四种桌面尺寸均通过。另查看浅色预览和最大尺寸深色截图，节点、连线与结论可见。浏览器记录和截图在本机 `docs/*.visual-check.*`。下列摘要对应生成时的原始字节，工作流程规格当时为 CRLF，仓库中 LF 版本的 SHA-256 为 `8480b7a6c5202f89561fe3a0d224ed8d795c0c436700e61eb7a660e2c91cda40`。

```text
diagram_type: architecture
output: docs/omp-base.html
specification_sha256: 5a4b0ba42ac56fcf7f0df79e795d9a60be565e8c7a4c112276a1b206e1db29ae
artifact_sha256: 8bd924d35896a9ace22d811fbbe6097c736d3ade002026e8502a66a976fd15dc
validation: 9/9 showcase, 0 errors, 0 warnings
visual_review: passed
correction_rounds: 1

diagram_type: workflow
output: docs/项目工作流程.html
specification_sha256: 74688dacbf7cd56d411b8d1694e110fa37d65e850c4e89c1ba50eea50edbda2b
artifact_sha256: 033ca2b0158bc31aa4246f92bda9e8b59a2efb9ab55f4c315ebc56420d1251d4
validation: 9/9 showcase, 0 errors, 0 warnings
visual_review: passed
correction_rounds: 0

diagram_type: workflow
output: docs/项目规划.html
specification_sha256: d7d7b804b1e34f6d84094c0a32293013a91ce763a029ace03fae807bfb8cc694
artifact_sha256: 6d27d4316227ae8d874b29baf40b9acf34b96da947e500cf9c721e81eedd967b
validation: 9/9 showcase, 0 errors, 0 warnings
visual_review: passed
correction_rounds: 0
```

### 此前的 555 架构图

[架构图](../../docs/omp-base.html)和[可编辑规格](../../docs/omp-base.architecture.json)由 Archify 2.16 校验。Chrome 对 1440×900、1600×1000、1920×1080、2048×1320 四种桌面尺寸的容纳检查均通过。另在 1440 和 390 像素宽度核对 12 个节点文字和 4 个视图切换，无横向溢出。目视检查 1440×900 浅色和 2048×1320 深色截图，节点文字、连线及结论均可见。

```text
diagram_type: architecture
output: docs/omp-base.html
specification_sha256: 4c47aa49c92107ac46bf0a998fb90012007d38e2ebb1a07f7830ad8f2d590d21
artifact_sha256: 924441641148c4a7fffa893e9bf7b28e9d6388fb04cee51f65c82ba59cc040e2
validation: 9/9 showcase, 0 errors, 0 warnings
visual_review: passed
correction_rounds: 0
```

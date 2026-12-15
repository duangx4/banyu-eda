# 板语如何建立在 Oh My Pi 上

2026-12-15 · OMP 单项与组合审板会话 · [OMP 改板架构图](../../docs/omp-base.html) · [试验复跑](README.md) · [结果](../../evidence/omp/README.md)

**首版用 Bun 加载 OMP SDK，由板语创建受限的 `AgentSession`。** OMP 负责模型、上下文、工具调用和事件流。板语负责提供哪些硬件操作、哪些事实来自工程、哪一份计划获准执行，以及工程是否通过独立验收。保持上游包原样，每次升级先复跑固定工况。

原有的[自然语言入口](../../practice/555-breathing/tools/timing_agent.py)预览目标周期和保留约束，直接执行时从新导出的 BOM 计算 R4 并修改副本。OMP 入口增加了审阅环节。用户能先看到 R4 的前后值、料号、标称周期和误差，再决定是否执行。两条入口共用[读取基准与独立验收](../../practice/555-breathing/tools/revise_timing.py)。

## 一次工具调用怎样完成

核对对象为 [Oh My Pi 上游](https://github.com/can1357/oh-my-pi)发布在 npm 的 [pi-coding-agent](https://www.npmjs.com/package/@oh-my-pi/pi-coding-agent/v/19.6.0)、[pi-agent-core](https://www.npmjs.com/package/@oh-my-pi/pi-agent-core/v/19.6.0) 和 [pi-ai](https://www.npmjs.com/package/@oh-my-pi/pi-ai/v/19.6.0) 19.6.0。版本、下载来源与完整性摘要见 [package-lock.json](package-lock.json)。下表行号对应安装后 `node_modules/@oh-my-pi/` 下的包内源码，按该版本复核。

| 环节 | 上游实现与定位 | 板语接法 |
| --- | --- | --- |
| 会话组装 | `pi-coding-agent/src/sdk.ts` 的 `createAgentSession`（2056）、工具选择（4348、5043）和 Agent 初始化（约 5545） | 每项任务传入工作目录、模型、设置、会话存储和工具。启动时核对注册表、活动工具和发给模型的工具。 |
| 模型请求 | `pi-ai/src/stream.ts` 的 `streamSimple`（878）统一流式响应。`pi-ai/src/providers/mock.ts` 的 `registerMockApi`（279）可接入本地测试模型。 | 本轮用预置响应驱动真实 SDK，比较时固定提供方、请求模型和预算，记录返回模型与用量。 |
| 工具调度 | `pi-agent-core/src/agent.ts`（2236）进入 `agentLoop`。`agent-loop.ts`（3451、3612、4041）处理调用、执行工具并回填结果。 | 工具定义声明参数和审批等级。模型传结构化值，板语决定调用哪个本地程序。每次工具执行结束可能先于有序写入对话历史，用 `toolCallId` 关联。 |
| 会话事件 | `pi-coding-agent/src/session/agent-session.ts` 的 `subscribe`（7369）、`prompt`（10414）、`abort`（14490）、`setModel`（15140） | 后续界面订阅事件报告进度。终止推理后单独检查 EDA 作业状态，防止重复写入。 |
| 记忆与恢复 | `pi-coding-agent/src/session/session-manager.ts` 的 `appendMessage`（4582）、`buildSessionContext`（5049）、`branch`（5146）、`inMemory`（5866） | 测试每项用独立内存会话。产品保存会话及其对应的工程版本。切换分支或压缩上下文后，重新读取当前工程和批准记录。 |

## 接入选择

| 方式 | 适用情况 | 首版处理 |
| --- | --- | --- |
| 完整 SDK 会话 | 可以显式传入模型、工具、技能和存储，保留上游会话管理。需 Bun 和匹配的原生依赖。 | 已跑通。作为本机入口，保留现有 Python 和 EDA JavaScript。 |
| CLI 与 RPC | 适合独立进程和已有前端。`pi-coding-agent/src/modes/rpc/rpc-mode.ts`（2159、2405、2453、2699）提供事件、输入、中止和状态查询。 | GUI 阶段复核。先将会话事件映射为用户能理解的改板进度。 |
| 直接使用 Agent Core | 提供消息循环和工具调用。宿主需自行接好技能发现、历史、上下文管理等能力。 | 暂不另建宿主，保留作运行环境受限时的备选。 |

### 配置中容易遗漏的三点

1. **显式工具清单。** `toolNames` 选择活动工具。SDK 的 `restrictToolNames: true` 配合 `allowRestrictedCustomTools: true`，才能在受限会话中启用列名的 `customTools`。单项基准每次注册一个工具，组合审板按工程注册只读检查。`banyu_preview_555` 仅接收秒数或 `null`，以及必须为真的 `preserveRouting`。`banyu_review_x1` 只接收 `revision`。`approval: "read"` 是工具声明，实际读写边界由工具实现和进程权限决定。
2. **MCP 与子代理。** 该版 `sdk.ts`（3252、4352）在受限模式下关闭 MCP 管理器及传入的 `mcpTools`。即便配置 `enableMCP: true` 也受前者约束。`task/executor.ts`（6007、6069、6159）对子会话也处理权限范围。首版通过明确注册的板语工具调用 CLI。后续要用 MCP 时，可让板语在工具内部调用固定服务和方法。先验证只读能力，限制同一副本同时只有一个写入者。
3. **Skills 的可见性。** `system-prompt.ts`（475、1075）生成默认列表时检查活动工具能否读取 `skill://`。下一阶段用 `skills` 显式指定 [赛项布局 Skill](../../.agents/skills/easyeda-pcb-layout/SKILL.md) 与本机 EasyEDA API 资料，提供只读、限定资源列表的 `readsSkillUris` 工具。通过检查模型输入和实际读取记录验证可见性。技能说明、完整文档与工具权限分开管理。

MCP、技能读取、子代理和 GUI 部分目前是源码调查与设计。当前五项试验关闭了这些入口。研发时让 OMP 编写、调试 Python 和 JavaScript 的环境，应使用独立目录与测试副本。用于验收的会话只接收已审查的工具，保留原始验证程序和答案，便于比较两种运行条件。

## 555 的执行边界

[会话工厂](session.mjs)为每项任务创建内存会话，关闭外部工具发现和模型回退。模拟调用、流式传输测试和真实模型入口共用同一份受限工具配置。模型参数中没有文件路径、任意代码、审批字段或写入动作。`--fresh` 由本机进程设置，工具从新建的基准副本导出资料。省略它时读取存档 BOM。

[网关适配](gateway.mjs)用 `registerCustomApi` 包装 OMP 自带的 `streamOpenAIResponses`。只发送任务原话、固定系统指令、预览工具和本轮工具交互，核对每次响应的 `response.completed`、模型标识、调用 ID 和结果文本。每项任务最多发送两次，每次输出上限 1024 token。HTTP 失败不发送重试，错误类别按有限的关键词归纳，实际归因还需网关确认。`live.py` 用当前项目的网关配置启动进程。模型目录中的凭据是本机占位值，网关凭据只在发向指定 HTTPS 端点时进入请求头。

[本机确认](review.py)以规范化 JSON 的 SHA-256 绑定任务 ID、目录、编辑器版本、原工程和导出文件哈希、原始需求、规格、计划与 `allowedRefs`。操作者确认或拒绝时独占创建 `decision.json`。批准后复算方案，核对已审阅的输出和工程副本，复制到新 `v2` 目录，再调用官方 CLI。保存返回后用另一个会话重开，由独立验证程序核对原理图、PCB、BOM 和 Gerber。拒绝、超时和验收失败保留记录，原决定不能再次用于写入。摘要用于防止误用旧方案，默认本机操作者和工作目录可信。

## PCB 局部改版

`--task pcb` 注册 `banyu_preview_pcb`。唯一参数 `operation` 接受 `c22`、`bypass`、`sdio`、`can`、`buck`、`crystal` 或 `null`。网关原始调用、SDK 调度参数与需求中的目标须一致。工具只返回排队或追问状态，单轮会话关闭后由 [本机审批程序](pcb_review.py) 生成方案。模型不能指定坐标、文件或审批动作。

审批摘要绑定运行目录、原话、任务、编辑器版本、脚本、基线原生文件和八份导出物。批准时重算并在新进程加载 [B05 执行程序](../../practice/B05/pcb_eco.py)，隔离各版本的工程路径。原生改动、原理图、重开导出、布局和模型检查分别使用五个独立会话。验收核对原生图元差异、网络和制造数据，复查压缩包与磁盘哈希。与 555 一样，假设本机文件和操作者可信。

`--from-task` 只在本机传递上一步任务。预览前回查每个父任务的确认、复测、工程和压缩包，按前一步输出摘要逐级校验至冻结归档。每次改版都要重新确认。新任务在改版前读取基线，在改版后另开进程复测两份工程，保留 `audit.json`。已完成的 `can`、`buck`、`crystal` 不再重复执行。不同顺序可以产生同名版次，须按历史和工程摘要区分。[整链复查](compare_chain.py)可另加 `--reopen`，从评审包提取原生工程，重新导出并比对。

## X1 只读审板

`--task x1` 使用同一会话工厂，单独选择指令、工具和请求预算。网关只接收本次需求、选版指令与工具定义。适配器检查发出的 `input` 只有一条用户消息，禁止第二次请求。OMP 在调度前可能删掉多余字段，因此 [网关适配](gateway.mjs) 在 SSE 中核对原始函数调用。[宿主](live.mjs) 再核对实际参数、题面中的版本和返回模型。单版接受 `B`、`C.2`、`C.3`。`compare` 对照 B 和 C.2，`sdio_diff` 对照 C.2 和 C.3。`candidate` 复核本机指定任务的输入与输出。版本未定时追问。

收到 `tool_execution_end` 后，宿主使用 OMP 的 `TERMINAL_TOOL_RESULT_ABORT_REASON` 结束本轮，核对工具结果并销毁会话。随后 [本机审板](x1_review.py) 分版本运行 [B05 主路径检查](../../practice/B05/critical_paths.py)。各版本在独立 Python 进程绑定工程目录。检查前后按固定顺序验证七份导出的组合 SHA-256 和原生工程文件摘要，核对版本、356 个逻辑脚、PCB 与 Gerber 摘要。缺文件、重名、摘要变化、工具参数或返回模型不符都会终止该项。

归档读数用于生成本机中文报告，比较数据组内差、时钟偏差、换层、参考铜缺口和小环。CAN、同步降压和晶振建议的依据见 [B05 工作单](../../practice/B05/CriticalPaths.md)。候选复核校验八份导出物及原生文件，旧题面仍指向原来的冻结归档。`--task x1` 没有编辑器、确认或写入入口。[核对程序](compare_x1.py) 重新读板并复算，比较两组记录与当前检查器的输出。该步骤验证可复现性，复用同一套几何算法。

## 通用工具与组合调用

[板语入口](banyu.py)绑定工程和请求范围。[组合会话](board.mjs)通过管道请求本机检查，每轮至多一项，每项至多一次。工具仅接收空参数，返回整数计数。原生文件、坐标、网名和审批摘要不进入工具回传。用户输入会原样发送，需使用可公开的题面。网关响应、工具名称、参数和历史回传在宿主与 SDK 两侧检查。超出范围、超出预算、缺项或基线改变时结束。

模型会话结束后，宿主只对命中 X1 C.10 电源直角工况的需求生成固定方案。确认时离线复算，独占记录决定，经同一份 [CLI 会话适配器](../../practice/555-native/cli.py)与[共享编辑器代码](../../tools/editor-common.js)改副本。原 555、J2、PCB 与新方案共用目录和摘要核对、一次性决定记录，各自执行专项复验。[组合调用实测与边界](../../evidence/omp/toolchain/README.md)

## 验证进度

| 步骤 | 截至 2026-12-15 的结果与待测项 |
| --- | --- |
| P0 真实模型 | 默认配置的请求曾返回 HTTP 403。独立 GPT 配置下，`gpt-6.3-astra` 和 `gpt-6.2-sol` 各通过一次 4 秒预览、缺参追问及 10 秒拦截。[两组实测对照](../../evidence/omp/live.json) |
| P1 读取工程 | `build_native.export` 和 `verify_native.bom` 从嘉立创副本取得 21 件物料。两次回放均通过。 |
| P2 确认与改版 | [模拟确认回放](exercise.py)在两个独立目录完成改版，重复确认均被拦截。另测拒绝、旧版本、摘要不匹配和超时。 |
| P2 独立验收 | `verify_native.verify` 和 `check_readback` 按 [555 验收表](../../cases/555-r4/README.md) 读回通过，基准未变。实物周期尚未测量。 |
| X1 审板 | 两款模型各通过单版两题、对照和追问。模型负责选择任务，板语本机复算和排序。[调用摘要](../../evidence/omp/x1.json) |
| X1 连续改版 | Astra 和 Sol 交替选择 SDIO、CAN、降压、晶振。本机用 `agent-test` 确认四个新任务，从 C.2 连续生成 C.6。两款模型各选择一次 `candidate`。[连续改版摘要](../../evidence/omp/chain.json) |
| P3 可迁移性 | [J2 侧插预检](../../evidence/omp/j2.json)已接入。双模型各通过正常替换、反极性、外壳干涉和缺参追问四个工况，另用测试确认重开副本。实际线束与装配另测。 |

555 任务中模型决定是否调用 `banyu_preview_555`、传入哪些参数以及如何解释结果。RC 计算和候选筛选由板语完成。验证独立选料和计算时，只给模型真实题面、基准事实、可核验的物料资料及通用工具，将专用脚本与预期答案留给外部验收。两类结果分开登记。

## 来源与发布范围

项目按 [当届规则摘要](../../rules/赛事规则.md) 保留原创工具、测试、来源和执行记录。上述 OMP 包声明 MIT。这里通过依赖引用，仓库只收录板语的代码、试验资料和锁文件。若后续分发依赖或打包可执行文件，随包核对并保留相应 `LICENSE`、`THIRD-PARTY-NOTICES` 和各依赖要求的声明。[图形查看器许可](../../docs/Archify-LICENSE.txt)随图提供。

# 板语 MCP 接口说明

## 适用范围

本服务通过本机 stdio 提供工程发现、保存版读取、报告核验和隔离副本复验。MCP 服务不调用在线模型。所用 MCP 客户端可以把工具结果交给其配置的模型，数据是否发送到模型提供方取决于客户端配置。

当前能力以 BoardKit 单页、双层 EPRO 工程为目标。修复操作只改新建副本。`fabricationApproved` 始终为 `false`，MCP 结果不代表实物验收或量产批准。

## 安装和启动

使用 Python 3.12，在赛项目录安装依赖。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -m pip install -r tools/boardkit/requirements-mcp.txt
```

为限定可发现和可写范围，推荐固定一个工作目录启动服务。

```powershell
& $py -I -B -X utf8 experiments/omp-base/mcp_service.py --workspace "D:/path/to/native-replay"
```

MCP 客户端配置应把 Python 可执行文件、参数和工作目录分别作为参数字段传入。路径有空格时仍保持每个参数单独一项。不要把密钥写进启动参数、工程文件或证据。

`--workspace` 和 `--project` 互斥。`--workspace` 固定搜索边界，启动后先调用 `banyu_list_projects`，再用 `banyu_open_project` 绑定明确工程。`--project` 用于启动时直接绑定只读查询工程。复验和修复需要 `--workspace`。

## 从文件夹开始

空文件夹和已有工程都用 `--workspace`。将上面的示例路径换成用户选定的文件夹。`--project` 仍要求目录中已有一份完整工程。

1. 客户端按初始化的 `instructions` 调用 `banyu_list_projects()`。支持 MCP Prompts 的客户端也可选用 `banyu_start`（板语 · 开始工作）。客户端负责发起对话，单独启动 stdio 进程不会弹窗。
2. 目标不明时，Agent 根据 `summary`、`question` 和 `options` 提一个问题并等待回复。用户可说编号或直接描述。按当时展示的顺序解释编号，不能把编号当成固定意图。
3. 已明确目标时直接传 `intent`。例如 `{"intent":"new_design"}` 跳过菜单，继续了解需求。`{"intent":"modify"}` 在缺工程时提示放入完整工程，多工程且目标不明时只询问工程。用户已点名时可直接调用 `banyu_open_project`，失败后不得继续处理旧绑定。
4. 文件变化后重新扫描。只读发现不会创建或切换工程。选项表示用户想完成的任务，不能当作写入授权。新建、一般性改版和生产资料整理仍需后续工具支持。

| 返回字段 | 含义 |
|---|---|
| `workspaceState` | `empty` 无工程或资料，`references` 有资料，`single` 或 `multiple` 有工程候选，`incomplete` 单一工程缺配套文件，`project_files` 有工程相关文件但无 `.eprj3`，`other` 有其他文件或链接，`partial` 扫描未完成 |
| `referenceCounts` | 按扩展名统计可能的文档、表格、图片和 PDF，不读内容或列出资料名 |
| `projects[].missingFiles` | 目录中未发现的配套文件类型。扫描报错时为 `null`。空数组仅表示找到了对应类型，完整性在绑定时核对 |
| `boundProject` | 仍在列表中的绑定工程相对路径，未找到时为 `null` |
| `nextAction` | `ask_intent` 询问目标，`discuss_requirements` 继续需求讨论，`provide_project` 或 `provide_references` 补输入，`choose_project` 确认工程，`open_project` 打开目标，`check_binding` 核实绑定，`retry_scan` 重扫，`continue` 按其他明确需求继续 |
| `options` | 可选的 `id` 和 `label` 列表，目标明确时为空。`intent` 可用 `unspecified`（默认）、`new_design`、`discuss`、`import`、`references`、`inspect`、`check`、`modify`、`optimize`、`derive`、`export` 或 `other` |

只想查看首轮问题时，可直接运行下面的预览。命令不会绑定或写入目标目录。

```powershell
& $py -I -B -X utf8 experiments/omp-base/check_mcp_workspace.py --workspace "D:/path/to/workspace"
```

## 工具接口

| 工具 | 参数 | 作用 |
|---|---|---|
| `banyu_list_projects(intent)` | `intent` 可省略 | 只读列出固定工作目录中的 `.eprj3` 候选，返回工作区状态及首轮问题 |
| `banyu_open_project(project)` | `project` 为工作目录内工程路径或工程目录 | 校验并切换本会话绑定 |
| `banyu_project_status()` | 无 | 返回绑定状态、当前文件是否变化及报告状态 |
| `banyu_inspect_verification()` | 无 | 读取绑定工程的 `verify.json` 摘要、指纹和最多 12 条违规样例 |
| `banyu_trace(identifier)` | 保存版 Track ID | 返回原线网络、层、毫米坐标、线宽和锁定状态 |
| `banyu_plan_route(net, start, end, widthMm)` | 网络名、两个毫米坐标、线宽 | 在当前双层 PCB 上给出保守同层走线建议，不写工程 |
| `banyu_resume_failed_board(source_run, repairs)` | 失败任务目录名和修复对象 | 在新副本执行局部修复、原生复验和保存重开核对 |
| `banyu_verify_board()` | 无 | 创建独立副本，执行两轮 ERC、严格 DRC、保存重开、BOM 与网表核对 |
| `banyu_pin(ref, pin)` | 位号和脚号字符串 | 返回保存版焊盘网络及最多 10 个同网焊盘 |
| `banyu_net(net)` | 准确网络名 | 返回网络焊盘，最多列出 12 项 |
| `banyu_changes()` | 无 | 只读检查已绑定编辑副本的保存差异 |
| `banyu_ticket(ticket)` | 完整交接单号 | 核验交接单与当前副本指纹 |

## 局部修复格式

`banyu_resume_failed_board` 的 `repairs` 可包含 `lines`、`vias`、`drill`、`via` 和 `replaceLine`。距离和线宽使用毫米。单次线段和过孔合计为 1 至 24 项，层号只接受 1 顶层或 2 底层。

```json
{
  "lines": [["CTRL", 1, 123.975, 92.305, 124.18, 92.1, 0.27]],
  "vias": [],
  "drill": 0.3,
  "via": 0.6
}
```

每条线格式为 `[net, layer, x1, y1, x2, y2, widthMm]`。每个过孔格式为 `[net, x, y]`。网络必须存在于已绑定 PCB。坐标及过孔必须位于板框安全内缩区域，线宽为 0.05 至 2.0 mm，过孔外径最大 2.5 mm。

`replaceLine` 只允许替换未锁定、未分组的单条保存线段。它必须指定原 `id`、同一 `net`、同一 `layer`，以及保留原始首尾点的 `points`。检测到原线中部同网分支时会拒绝替换。

修复前会核对绑定指纹、失败运行记录和允许的工作区。任何成功或失败的原生操作都保留独立副本及日志，源工程不覆盖。失败结果包含失败阶段和尝试副本路径，工具调用方应据此继续检查。

## 状态含义

| 状态 | 含义 |
|---|---|
| `unbound` | 尚未绑定工程 |
| `available` | 保存文件与绑定快照一致 |
| `passed` | 当前文件有匹配指纹，并有完整原生复验、独立重开、BOM 和网表证据 |
| `failed` | 复验报告明确存在 ERC 或严格 DRC 问题，或原生执行失败 |
| `unverified` | 证据缺少指纹或完整复验链，不能据此认定通过 |
| `stale` | 报告或复验证据指纹与当前保存工程不匹配 |
| `unavailable` | 工程、报告、参数或原生服务不能安全读取或处理 |
| `planned` | 路由建议通过本地几何检查，尚未调用原生 EDA 复验 |
| `unroutable` | 当前保守搜索范围内没有可用建议 |

`planned` 不是 DRC 通过。复验后仍需检查 `rounds` 两轮结果、`verification`、`geometry`、BOM 与网表字段。旧报告没有 PCB 或工程指纹时返回 `unverified`。

## 已知限制

- 路由建议限局部同层八方向搜索，不执行拆线、换层、打孔、器件移动或铜区重算。
- 原生接续限本机 `native-replay/boardkit-*` 失败任务和当前双层 BoardKit EPRO。
- MCP 本身不会代替设计语义审查，也不会放行制造。
- 当前测试使用临时目录与公开合成练习板。用户 EPRO 的真实改版尚待验收。
- OMP 未加载该 MCP 服务。当前接入方式是由任意兼容 stdio 的 MCP 客户端独立启动。

## 复跑命令

从赛项目录运行。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -I -B -X utf8 experiments/omp-base/test_mcp.py
& $py -I -B -X utf8 experiments/omp-base/check_mcp_workspace.py
& $py -I -B -X utf8 experiments/omp-base/check_mcp_stdio.py --workspace practice/555-breathing/native-checked/v1/Breathe
& $py -I -B -X utf8 experiments/omp-base/check_mcp_board.py
```

`check_mcp_board.py` 会在 `native-replay/` 中生成隔离测试副本并调用本机嘉立创 CLI。`check_mcp_flash.py --retry-test` 会通过本机配置的 OpenCode Go 账户调用 DeepSeek Flash，仅对公开合成练习板发起模型请求。在线联测可能产生账户用量，运行前应确认当前模型和账户策略。

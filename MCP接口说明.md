# 板语 MCP 接口说明

## 适用范围

本服务通过本机 stdio 提供工程发现、保存版读取、报告核验和隔离副本复验。MCP 服务不调用在线模型。所用 MCP 客户端可以把工具结果交给其配置的模型，数据是否发送到模型提供方取决于客户端配置。

当前能力以 BoardKit 单页、双层 EPRO 工程为目标。修复操作只改新建副本。`fabricationApproved` 始终为 `false`，MCP 结果不代表实物验收或量产批准。

## 安装和启动

**DeepSeek Harness** 用户可将 `Banyu-MCP-M7-DSH.zip` 放到工作目录，让 Agent 按包内 [README.md](tools/mcp-dsh/README.md) 直接运行 ZIP。安装器使用独立虚拟环境，写入所选 profile 的 Cordis 配置，先只读自检。Harness 中的入口工具名为 `mcp__banyu__banyu_list_projects`。参见[打包与测试](evidence/mcp/M7-DSH.md)。

**从源码启动**时使用 Python 3.12，在赛项目录安装依赖。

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
4. 文件变化后重新扫描。只读发现不会创建或切换工程。选项表示用户想完成的任务，不能当作写入授权。新板需要已确认的规格与设计数据，一般性改版仍受工具能力限制。

| 返回字段 | 含义 |
|---|---|
| `workspaceState` | `empty` 无工程或资料，`references` 有资料，`single` 或 `multiple` 有工程候选，`incomplete` 单一工程缺配套文件，`project_files` 有工程相关文件但无 `.eprj3`，`other` 有其他文件或链接，`partial` 扫描未完成 |
| `referenceCounts` | 按扩展名统计文档、表格、图片和 PDF。仅 `intent=references` 时另给出最多 80 个资料相对路径，不读内容 |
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
| `banyu_read_reference` | `path`、可选 `page`、`start` | 只读指定资料，返回来源、行号、待确认项和摘要 |
| `banyu_preview_board` | `requirement`、`design`、`version`、可选 `references` | 只在内存预览新设计，返回一次性 `planId` 和目标目录 |
| `banyu_create_board` | `plan_id`、`confirm` | 在新版本中建板、保存、独立重开复验，成功后生成评审包 |
| `banyu_open_project(project)` | `project` 为工作目录内工程路径或工程目录 | 校验并切换本会话绑定 |
| `banyu_project_overview` | `offset` 默认 0，`limit` 默认 30，最大 60 | 核对版本，列出板框、网络、焊盘数和分页器件布局 |
| `banyu_project_status()` | 无 | 返回绑定状态、当前文件是否变化及报告状态 |
| `banyu_inspect_verification()` | 无 | 读取绑定工程的 `verify.json` 摘要、指纹和最多 12 条违规样例 |
| `banyu_trace(identifier)` | 保存版 Track ID | 返回原线网络、层、毫米坐标、线宽和锁定状态 |
| `banyu_plan_route(net, start, end, widthMm)` | 网络名、两个毫米坐标、线宽 | 在当前双层 PCB 上给出保守同层走线建议，不写工程 |
| `banyu_resume_failed_board(source_run, repairs)` | 失败任务目录名和修复对象 | 在新副本执行局部修复、原生复验和保存重开核对 |
| `banyu_preview_project_change(repairs, version)` | 明确线段/过孔改动和新版本名 | 只读检查已绑定工程，返回一次性变更票、源指纹及隔离副本位置 |
| `banyu_apply_project_change(change_id, source_sha256, confirm)` | 最近变更票、源指纹和显式确认 | 在工作区新副本应用改动，并运行原生 ERC/严格 DRC、重开、BOM 与逐脚网表核对 |
| `banyu_verify_board` | `source_sha256`、`version`、`confirm` 均可省略 | 默认只预览，明确确认后在副本执行双轮原生复验并打包 |
| `banyu_pin(ref, pin)` | 位号和脚号字符串 | 返回保存版焊盘网络及最多 10 个同网焊盘 |
| `banyu_net(net)` | 准确网络名 | 返回网络焊盘，最多列出 12 项 |
| `banyu_changes()` | 无 | 只读检查已绑定编辑副本的保存差异 |
| `banyu_ticket(ticket)` | 完整交接单号 | 核验交接单与当前副本指纹 |

## 建板与复验

**旧客户端需要更新**。`banyu_verify_board()` 现在返回 `requires_confirmation`。宿主负责取得用户对目标工程和写入位置的授权。`confirm=true` 是调用方的声明，MCP 服务无法证明真人已经点击确认。

### 空目录新建

1. Agent 先核对用途、供电、机械条件与交付目标，按实际库件准备设计。调用 `banyu_preview_board`，传入需求文本 `requirement`、版本名 `version` 和设计对象 `design`。[已实建的双路指示板规格](cases/boardkit/indicator.toml)用 Python `tomllib` 解析为字典即可传入。设计数据由调用方提供，服务不会从自然语言直接猜电路。
2. 简写设计可直接给出 `name`、`size`、`ground` 和 `parts`。工程名以英文字母开头，最多 48 字符。`size` 为宽和高，范围各 5 至 160 mm。器件按位号给出 `[C料号, 型号, 封装, 脚号到网络的映射, x, y, 旋转角度, 可选显示名]`。坐标单位为 mm，未连接脚填 `-`。还可传入 `rails`、`widths`、`priority`、`pinNames`、`limits`、`refs`、`legends` 和 `keepouts` 等。预览校验设计结构及已声明的电源约束。真实库脚、可布通性和制造能力不能由预览保证。
3. 确认后，在同一会话向 `banyu_create_board` 传 `{"plan_id":"返回的 planId","confirm":true}`。新预览、切换绑定或一次执行都会使旧计划失效。`--project` 不接受建板。原生 CLI 查库可能联网，请按项目数据边界选择允许的工作区。较慢机器请为客户端预留足够的工具调用时间，布线计算单独限时 240 秒。

### 已有工程

把完整工程子目录放入工作区，保留 `.eprj3`、`pcb` 和 `sch`。若工作区根部就是工程，可只读查询。复验需改用它的上级目录作为工作区，避免新副本被写进源工程。

1. `banyu_open_project` 绑定选中工程，`banyu_project_overview` 核实板框和版本，`banyu_pin`、`banyu_net` 查保存版事实。源文件改变后重新绑定。
2. `banyu_verify_board` 先传 `{"version":"review-A"}` 查看源工程、指纹和目标位置。获准后传 `{"version":"review-A","source_sha256":"返回的 sourceProjectSha256","confirm":true}`。未指定版本名时，复验会分配随机新目录。
3. 版本名限 1 至 48 个字母、数字、中文、下划线或连字符。目标固定为工作区下 `boardkit-版本名`，已有目录拒绝覆盖。源绑定保持不变，可用返回的 `project` 另行绑定新版本。

两条路径均先验证原生工程，再在新会话重开核对。只有 `status=passed` 才返回 `archive`、`archiveSha256` 和 `bomPath`。`review.zip` 含可编辑工程、BOM 和 `review.json`，解压后保持目录结构打开。复验报告、原始日志和参考资料不在压缩包里。失败看 `failureStage`、`attemptedCopy` 和 `runPath`。工具结果不批准制造。

### 参考资料

仅在用户选择资料后传 `intent=references` 列出相对路径，再用 `banyu_read_reference` 读取选中路径。最大 16 MiB，支持 TXT、Markdown、CSV、TSV、DOCX 段落、XLSX 缓存值、文字 PDF 和 Windows 本地图片 OCR。旧 XLS 和 SVG 请先转换。`page` 为 PDF 页或工作表序号，`start` 为起始行，均从 1 开始。每次最多 40 行，长行截断后不能引用。无文字时报告 `no_text`，不会从图形推断几何尺寸。

`pendingLines` 提醒核对，不能用作自动授权。引用时把已确认的 `{path,sha256,page,line,confirmed:true}` 放入预览的 `references` 数组。工具会检查原文摘要，明确标注的板框尺寸、最大宽长和输入电压会与设计比较。其他文字仅作溯源。执行前若资料变化则停止，须重读并重新预览。将资料交给外部模型前还应确认客户端的数据策略。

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

### 已有工程的受控局部改版

M7 增加通用工程的预检与执行入口。对已经绑定、位于固定工作区工程子目录中的 BoardKit 单页双层工程，先调用 `banyu_preview_project_change`。`repairs` 格式与上文一致，`version` 指定一个尚不存在的副本版本。预检只核对保存快照、已有网络、板框范围、线宽、层号和单线替换约束，返回源指纹、变更网络、目标副本和一次性 `changeId`。它不运行 DRC，也不判定电路意图、净距或可制造性。

只有用户明确授权本轮改版写入副本后，才调用 `banyu_apply_project_change`，传回 `changeId`、预检得到的 `sourceProjectSha256` 和 `confirm=true`。绑定、文件快照、票据或指纹改变会拒绝执行。每张票仅消费一次。通过预检不代表改版成功，只有结果完成原生编辑、双轮 ERC/严格 DRC、独立保存重开及 BOM/逐脚网表核对后才能报告通过。失败时保留新副本和阶段日志，源工程仍须保持不变。

本地回归目前验证了预检、未确认、错指纹、源文件变化和票据重放拒绝，尚未执行真实局部改版的原生 CLI 阶段。陌生工程和用户指定的具体改动仍需单独验证。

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
- M7 局部改版限工作区内的完整单页、双层 BoardKit EPRO。预检不验证走线净距或设计意图，原生复验不可省略。
- MCP 本身不会代替设计语义审查，也不会放行制造。
- 当前测试包括双路指示板新建和指定的历史 555 工程接手。陌生工程泛化、用户实际改版仍待验收。
- OMP 未加载该 MCP 服务。当前接入方式是由任意兼容 stdio 的 MCP 客户端独立启动。

## 复跑命令

从赛项目录运行。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -I -B -X utf8 experiments/omp-base/check_mcp_m6.py
& $py -I -B -X utf8 experiments/omp-base/test_mcp.py
& $py -I -B -X utf8 experiments/omp-base/check_mcp_workspace.py
& $py -I -B -X utf8 experiments/omp-base/check_mcp_stdio.py --workspace practice/555-breathing/native-checked/v1/Breathe
& $py -I -B -X utf8 experiments/omp-base/check_mcp_board.py
```

按需选择。`check_mcp_m6.py` 默认在 `native-replay/` 新建工作区，从零建双路指示板并用公开 555 V1 验证已有工程，调用本机 CLI。可单独指定 `--only build`、`--only existing` 或 `--only references`，最后一种只验证资料。`check_mcp_board.py` 另做隔离修复。`check_mcp_flash.py --retry-test` 通过 OpenCode Go 调用 DeepSeek Flash，仅使用公开练习板，可能产生账户用量。

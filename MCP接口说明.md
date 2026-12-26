# 板语 MCP 接口说明

## 适用范围

本服务通过本机 stdio 提供工程发现、只读保存版读取、报告查询、参考资料和提示词。MCP 不操作工程文件、不运行 CLI、不调用在线模型。所用 MCP 客户端可以把工具结果交给其配置的模型，数据是否发送到模型提供方取决于客户端配置。

当前只读上下文支持单板单页目录工程，已验证双层和含 SIGNAL 内层的四层开发样本。独立 PAD 只支持无网络、同心且孔径等于外径的圆形非金属化孔。epan2 文件只参与指纹核对。MCP 结果不代表实物验收或量产批准。

M11 开发版按 .eprj3、.epcb2、.esch2、.ecfg、.epan2 的相对路径和内容摘要核对版本。校验工程索引及 PCB、SCH_PAGE 文档头。仅原理图改变时查走线和无参查验证也会返回 `stale`。重新调用 `banyu_open_project` 后再读，切换失败会解除旧绑定。未列入清单的附件不受该指纹保护。见[实测与限制](evidence/mcp/m11/02-snapshot.md)。

## 安装和启动

**DeepSeek Harness** 用户可将 `Banyu-MCP-M11-dev.zip` 放到工作目录，让 Agent 按包内 [README.md](tools/mcp-dsh/README.md) 直接运行 ZIP。安装器使用独立虚拟环境，写入所选 profile 的 Cordis 配置，先只读自检。Harness 中的入口工具名为 `mcp__banyu__banyu_list_projects`。本开发包尚未通过真实客户端验收。

**从源码启动**时使用 Python 3.12，在赛项目录安装依赖。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -m pip install -r tools/mcp-dsh/requirements-dsh.txt
```

为限定可读取范围，推荐固定一个工作目录启动服务。

```powershell
& $py -I -B -X utf8 src/banyu/stdio.py --workspace "D:/path/to/native-replay"
```

MCP 客户端配置应把 Python 可执行文件、参数和工作目录分别作为参数字段传入。路径有空格时仍保持每个参数单独一项。不要把密钥写进启动参数、工程文件或证据。

`--workspace` 和 `--project` 互斥。`--workspace` 固定搜索边界，启动后先调用 `banyu_list_projects`，再用 `banyu_open_project` 绑定明确工程。`--project` 用于启动时直接绑定只读查询工程。两种模式均只读。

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

## M11 普通副本比较

用 `--workspace` 指向两个工程的共同上级。先调用 `banyu_open_project` 绑定候选目录，再向 `banyu_changes` 传入 `{"baseline":"before/Breathe"}`。无参时普通工程仍返回 unavailable。该参数不切换当前绑定，不能传绝对路径、上级路径或当前目录本身。

核对 baseProjectSha256、projectSha256 和两版 PCB 指纹。groups 分列类别与计数。changes 最多 100 项，直线宽度字段 beforeMil、afterMil 使用 mil。先确认 status，再检查 truncated、unresolvedFiles 与 groups 中的 unmatched、file_only 和 not_covered。根目录 BOM.csv 按文件另计，原理图不推断逐脚等价。改版范围须独立比对，详见[普通副本实测](evidence/mcp/m11/04-ordinary-copy.md)。

## M10 只读参考与原生 CLI 提示

M10 MCP 只提供工程事实、资料和提示，不执行工程创建、改版或复验。Agent 需要改板时，先读取当前保存版与约束，再按 [M8 CLI 直操作流程](tools/M8-CLI直接操作流程.md) 自行运行嘉立创 CLI。写入放在隔离工程副本中，由 Agent 自己准备每批 CLI 命令文件，检查回读和原生结果。

CLI `invoke --code-file` 执行编辑命令文件。Agent 根据当前同版本 CLI 的命令接口与工程上下文组织操作，按批保存并重新读取结果。CLI 返回成功只代表命令执行状态，须由实际几何回读和原生 ERC、严格 DRC、网表及保存关闭重开的结果判断。MCP 返回的 `nativeChecks: null` 表示当前保存 PCB 本身不含可确认的原生检查结果。

## 审查数据

提示词 `banyu_start` 引导选择任务，`banyu_hardware_review` 用于硬件审查，`banyu_cli_operator` 说明如何用官方 CLI 在独立副本复验。

- `banyu_open_project` 解析或范围校验失败后解除旧绑定。工程文件改变时，重新绑定并核对指纹，再使用上下文。
- `banyu_pcb_context` 返回 identity、pcbSha256、savedEvidence、netClasses、ruleSelectors 和对象列表。坐标为原生 mil，X 向右、Y 向下，boardBounds 单独用 mm。使用 kind=constraint 获取受支持的约束区域。
- `include_review=true` 增加 reviewFacts。全板网络按名称排序，使用同一 offset、limit 独立分页，不受对象过滤影响。每网最多返回 16 个焊盘 ID，线长只累计各层直线段。宽度与长度单位为 mil。网络归属不能证明物理连通。
- savedFillFlags 统计保存的填充标志。铜区定义、保存填充和原生重建结果分开处理。freshness 与 effectiveRulePriority 在 savedEvidence 中均保持 unknown。保存文件无法确定的实时工程 UUID、CLI 版本留空。

## 两个焊盘之间的走线

**只查路径摘要**时用 `{"paths_only":true,"path_pairs":[{"start":"U2.8","end":"C5.1"}]}`。返回 PCB 与工程指纹、savedEvidence 和 pathSummary。paths 按输入顺序列出选择器、共同网络、状态、原因、orderedIds、平面长度、换层和最窄线段。method 和精度限制只返回一次。该模式省去对象页、规则全文、已有报告和分段坐标。请勿同时指定筛选条件、非默认分页、SVG 或 include_review。无路径参数或参数冲突返回 unavailable。要核对重复脚号或逐段坐标时去掉 paths_only。

调用 `banyu_pcb_context` 时可选传入 `path_pairs`。下例用同一次读取核对两条供电线和对应地线。

```json
{
  "limit": 1,
  "path_pairs": [
    {"start": "U2.8", "end": "C5.1"},
    {"start": "U2.8", "end": "C7.1"},
    {"start": "U2.1", "end": "C5.2"},
    {"start": "U2.1", "end": "C7.2"}
  ]
}
```

每批 1 至 8 对，端点为区分大小写的位号.脚号或保存版焊盘对象 ID。返回的 `pathEvidence` 按请求顺序排列，使用同一 PCB 指纹下的全板对象，独立于对象页和过滤条件。文件已变化时先重新绑定。重名端点返回候选总数和前 16 个 ID，可用 object_id 核对后指定。

| 路径状态 | 含义 |
|---|---|
| chain_found | 在支持的几何中找到平面长度最短的一条链。steps 按行进方向列出对象 ID、端点、层和线宽。planarLengthMil 只加直线长度，layerChanges 为换层次数，narrowestTraceIds 列出链内并列最窄段。 |
| different_nets | 两个焊盘有不同的已命名网络，未尝试跨网追踪。 |
| unknown | 查看 reason 及候选。包括脚号歧义、未分配网络、焊盘层不支持、中心无唯一端点、找不到受支持的链或超过 128 步。不能据此报断路。 |

优先用同层、同网、端点完全相同的直线求最短链，reason 为 saved_centerlines。焊盘和过孔中心允许 0.0001 mil 的保存精度差，每层须唯一匹配。仅在启用铜层为 1 和 2 时通过 layerId 12 的 NORMAL 普通过孔换层。多层板仅追踪同层。未建模穿孔焊盘、线段中部相交、边缘接触、弧线、铜区和孔深。过孔步骤的坐标为匹配的进出线端点。长度从 mil 换算为 mm 时乘 0.0254。不同几何链的电流分配、实际导通、回流路径与载流能力未知。

**CLI 保存后的精度差**。精确链不存在时，才检查两端都孤立的直线。要求两端坐标和线宽均在四位小数 mil 网格上。两端各自在 0.0001 mil 内只有一个同层同网相邻端点，且坐标和相邻线宽取四位小数后均吻合，才允许作为候选。结果标记为 chain_found 和 rounded_line_candidate，详情保留每段原坐标，长度仅累加保存的线段。不要把它当精确接点或用末位小数差判定缩颈。须用同版原生 CLI 重开复验。见[原生闭环实测](evidence/mcp/M9-roundtrip.md)。

### 路径追不全时的复查点

省略 `paths_only`，在 `pathEvidence` 中查看可选的 `endpointComparison`。仅对同网、无完整链的两侧比较同层位置。优先使用各自精确链可达的线端。双层 NORMAL 过孔若仅一面有唯一线端，另一面可将过孔中心列为复查点。只有一个焊盘完全没有线端、另一焊盘有唯一线端时，才用前者的中心。两端都缺失、中心匹配歧义或层不支持时不补点。所有复查点都不会添加路径或改变原状态。

| status | 返回内容 |
|---|---|
| unique | 在参与比较的位置中有唯一最近点对。startSide、endSide 按请求方向给出 layer 和 pointMil。线端给出 traceCount、前 16 个 traceIds 和最大线宽 maxWidthMil。未匹配中心给出 kind 为 pad 或 via 及对象 id。 |
| ambiguous | 最小和次小距离相差不超过 0.0001 mil。只报最小距离，不挑点。 |
| no_common_layer | 两侧没有可比较的共同层。 |
| pair_limit | 单对焊盘需比较超过 250000 个同层点对，跳过搜索，不返回部分最小值。 |

startNodeCount 和 endNodeCount 统计两侧位置数，sameLayerPairs 为同层组合数。separationMil 是位置间的直线距离，不能当铜间距或推荐补线长度。即使距离为零，仍须核对同版本原生检查。见[实验与局限](evidence/mcp/M9-endpoints.md)。

## M10 复核 DRC 清零原因

使用 `--workspace` 指定两个版本的共同上级目录。以下以[原生演示](evidence/mcp/M10-track.md)输出目录为工作区。先调用 `banyu_open_project` 传入 `{"project":"mixed/Breathe"}`，再调用 `banyu_inspect_verification`。

```json
{
  "track_baseline": "before/Breathe",
  "track_report": "mixed.track-cross.json"
}
```

- `track_baseline` 是原版工程目录。路径均相对工作区，不能跨目录边界。省去 `track_report` 得到保存版推算 `saved_estimate`。记录与两版指纹、CLI 版本、四组下限和逐段错误一致时返回 `matched_local_cli_record`。记录须来自可信本机，未做签名认证。传入有误的记录不会退回估算。
- 如用户明确批准下限为 3 mil，可追加 `"approved_min_mil":3`。匹配时 `approval=caller_declared_new_limit`，不匹配时为 `different_from_declared_limit`，省略为 `not_inferred`。授权声明不改变归因，不代表审批凭证或整板验收。
- `counts` 按 `oldOld / oldNew / newOld / newNew` 列出违规数，前半表示走线版本，后半表示下限版本。仅在记录吻合时提供 `cliCounts`。示例结果为 `mixed`，四格为 2、0、1、0。改后按原下限仍违规的 ID 见 `candidateViolations.underOriginalLimit`，按新下限看 `underCurrentLimit`。两个数组各限 100 条，任一超限标记 `candidateViolations.truncated`。
- `rows` 按 ID 展示线宽变化和违规段，含网络、层、改前改后宽度、原因和未通过的组合。最多显示 100 行，另附 `rowCount` 与 `truncated`。汇总计数覆盖全部直线。遇到截断请查本机完整报告。
- 只支持同板双层、唯一默认 TRACK 最小线宽、直线 ID 和路径稳定的改版。遇到网络类、区域、分层覆盖、端点变化、记录不一致等返回 `unknown`。已绑定工程发生变化时先重新绑定，核对版本并重新生成记录。无论结果如何均不授权改板。

## 工具接口

| 工具 | 参数 | 作用 |
|---|---|---|
| `banyu_list_projects(intent)` | `intent` 可省略 | 只读列出固定工作目录中的 `.eprj3` 候选，返回工作区状态及首轮问题 |
| `banyu_read_reference` | `path`、可选 `page`、`start` | 只读指定资料，返回来源、行号、待确认项和摘要 |
| `banyu_open_project(project)` | `project` 为工作目录内工程路径或工程目录 | 校验并切换本会话绑定 |
| `banyu_project_overview` | `offset` 默认 0，`limit` 默认 30，最大 60 | 核对版本，列出板框、网络、焊盘数和分页器件布局 |
| `banyu_project_status()` | 无 | 返回绑定状态、当前文件是否变化及报告状态 |
| `banyu_pcb_context(region, net, kind, object_id, offset, limit, include_svg, include_review, path_pairs, paths_only)` | 均可省略。区域为 `[xmin,ymin,xmax,ymax]` mil | 只读当前保存版 PCB 对象、网络、层、规则及指纹，支持路径追踪、摘要、筛选和 SVG |
| `banyu_inspect_verification` | 可选 `track_baseline`、`track_report`、`approved_min_mil` | 无参读取 `verify.json` 摘要、指纹和最多 12 条违规样例。指定原版时复核直线线宽 |
| `banyu_trace(identifier)` | 保存版 Track ID | 返回原线网络、层、毫米坐标、线宽和锁定状态 |
| `banyu_pin(ref, pin)` | 位号和脚号字符串 | 返回保存版焊盘网络及最多 10 个同网焊盘 |
| `banyu_net(net)` | 准确网络名 | 返回网络焊盘，最多列出 12 项 |
| `banyu_changes(baseline=None)` | 可选原工程相对目录 | 传入时对照已绑定候选，无参保留旧会话检查 |
| `banyu_ticket(ticket)` | 完整交接单号 | 核验交接单与当前副本指纹 |

M10 MCP 暴露 12 个只读工具和三个提示词。新建、复验、路线候选、改版计划票据与应用工具不对 MCP 客户端暴露。用户要求改工程后，由 Agent 通过本机 CLI 在隔离副本直接操作。

## M6/M7 写入接口历史说明

当前 M10 MCP 不暴露以下旧版工程写入接口：banyu_create_board、banyu_resume_failed_board、banyu_apply_project_change 和带确认执行功能的 banyu_verify_board。它们不应作为当前客户端操作指引。

Agent 接到工程改动请求后，由 MCP 读取保存版事实和约束，再根据 M8 CLI 直操作流程自己运行原生 CLI。用户授权和工作区范围仍须遵守，写入始终放入隔离工程副本。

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

`passed` 或 `failed` 是读取工程目录中已有报告的摘要，MCP 不会运行复验。旧报告没有 PCB 或工程指纹时返回 `unverified`。

## 已知限制

- 当前 PCB 上下文不能判定器件碰撞、净距、完整连通性或可布线性。
- MCP 不写工程、不执行 CLI、不调用 ERC 或 DRC，也不代 Agent 生成路由。
- 用户实际改板须由 Agent 自己直接运行原生 CLI，并按照隔离副本、逐批回读和保存重开流程验收。
- OMP 未加载该 MCP 服务。当前接入方式是由任意兼容 stdio 的 MCP 客户端独立启动。

## 复跑命令

从赛项目录运行。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -I -B -X utf8 experiments/omp-base/check_mcp_workspace.py
& $py -I -B -X utf8 experiments/omp-base/check_mcp_stdio.py --workspace practice/555-breathing/native-checked/v1/Breathe
& $py -B -X utf8 -m unittest tools.boardkit.test_m8_extract tools.boardkit.test_m8_query tools.boardkit.test_m9_evidence
& $py -B -X utf8 experiments/omp-base/check_m92_stdio.py
& $py -B -X utf8 -m unittest tools.boardkit.test_m9_paths
& $py -B -X utf8 experiments/omp-base/check_m9_paths.py --html
& $py -I -B -X utf8 tools/mcp-dsh/test_configure.py
```

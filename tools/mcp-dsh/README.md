# 板语 MCP M11 · DeepSeek Harness 开发包

本包供隔离回归，兼容 M10 无参查询。仅改原理图也会使走线与报告查询过期，请重新绑定。尚未完成真实客户端试用、随包工程和升级恢复验收。下文为已有操作说明，历史复验脚本需从对应源码取得。

## 普通交付包复核

先绑定 delivery/project，单独向 banyu_inspect_verification 传入 `{"manifest":"delivery/manifest.json"}`。consistent 仅表示记录与保存版在所核对范围内一致。报告来源、极性、可编辑性和实物仍需独立核实。详见[格式和整理步骤](docs/verification-format.md)。

## 比较普通工程副本

在同一工作区放置 before/Breathe 和 after/Breathe。先用 banyu_open_project 绑定 after/Breathe，再调用 banyu_changes 并传入 `{"baseline":"before/Breathe"}`。原版必须是工作区内另一个完整目录。无参调用保留旧编辑会话行为。

逐条核对 changes 的图元 ID、网络、层和前后值。最多返回 100 条，检查 count、truncated、groups、changedFiles 和 unresolvedFiles。unmatched 表示缺少一侧对象，file_only 仅证明文件变化。原理图与根目录 BOM.csv 只核对文件摘要，其他附件不在范围。无 BOM 时还需另行核对导出。两版指纹及时间点须另行确认，结果不批准任何改动。旧票据由 banyu_ticket 核对。

## 复核改版线宽

把原工程和改后工程分别放在工作区内的 before/Breathe 和 mixed/Breathe。先用 banyu_open_project 绑定 mixed/Breathe，再调用 banyu_inspect_verification，传入 `{"track_baseline":"before/Breathe"}`。查看 candidateViolations.underOriginalLimit 和 underCurrentLimit，按 rows 查网络、层和线宽。saved_estimate 仅为保存版推算。

有可信本机记录时可同时传入 `"track_report":"mixed.track-cross.json"`。记录须由源码中的 experiments/omp-base/check_m10_drc.py 在独立副本上生成，安装包只读记录。仅用户明确批准下限时传 approved_min_mil。matched_local_cli_record 表示与所给记录相符，不能认证记录来源。仅支持双层板、单一默认 TRACK 下限、直线对象稳定的改版。遇到 unknown 或 stale，请核对工程版本与规则后再评审。

## 查询路径

若路径 reason 为 rounded_line_candidate，说明新线段两端与既有端点存在保存精度差。用详情核对两端坐标，结合原生 CLI 重开后的严格 DRC 判断。摘要保留实际保存的线宽和长度，不能单凭取整差异判定电气故障。

只需路径摘要时，调用 banyu_pcb_context 并传入 `{"paths_only":true,"path_pairs":[{"start":"U2.8","end":"C5.1"}]}`。pathSummary 保留对象顺序、平面线长、换层、最窄线宽和原因。需要端点候选及分段坐标时去掉 paths_only。

可用 banyu_pcb_context 的 path_pairs 追踪保存的走线，例如 `{"limit":1,"path_pairs":[{"start":"U2.8","end":"C5.1"}]}`。只查同网直线端点和双层普通过孔，缺少路径时请核对原生工程。

## 安装

把 `Banyu-MCP-M11-dev.zip` 放进你想让板语访问的工作文件夹，在原生 Harness 桌面版打开该目录，发送下面这句话。

> 读取当前目录 Banyu-MCP-M11-dev.zip 内的 README.md，按说明用 Python 3.12 直接运行这个 ZIP 安装到 desktop，工作区用 ZIP 所在目录。保留其它配置。安装后实际调用 mcp__banyu__banyu_list_projects 并报告结果，不改工程。

## 给 Harness 的步骤

适用 Windows x64、Python 3.12 和支持 `@deepseek-ai/dsh-mcp-client` 的 DeepSeek Harness。首次安装需要联网从 Python 包索引安装依赖。仅使用用户指定的可信 ZIP。用户只要求阅读时不要执行安装。

1. 取得指定 ZIP 的绝对路径，核对目标是桌面版的 `desktop`。在 ZIP 所在目录用 PowerShell 运行下面的命令，首次安装可给命令预留 5 分钟。默认使用 ZIP 所在目录作为板语工作区。无需解压、全局 pip 或手写 JSON。

```powershell
$zip = (Resolve-Path -LiteralPath '.\Banyu-MCP-M11-dev.zip').Path
$py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
if (Test-Path -LiteralPath $py) {
    & $py -I -B -X utf8 $zip --install --profile desktop
} else {
    py -3.12 -I -B -X utf8 $zip --install --profile desktop
}
if ($LASTEXITCODE -ne 0) { throw '安装失败，请报告第一条错误' }
```

2. 脚本在 `$DSH_HOME/mcp/banyu-m8/<版本摘要>/` 建独立虚拟环境，安装依赖，启动真实 stdio 自检，检查 12 个只读工具并只读列出工程。默认 `DSH_HOME` 为当前用户的 `.dsh`。仅在自检通过后，将一个 `insert` 条目合入 `profiles/desktop/cordis.patch.yml`。已有配置改动前同目录备份，原有手工同名配置会阻止注册。不要发送配置全文或备份。可将 `desktop` 换成已启用的 `web` 或 `headless`。
3. 核对输出。在 Harness 里实际调用 `mcp__banyu__banyu_list_projects`。分开报告脚本自检和 Harness 调用结果。若工具未出现，提示用户完全退出再打开 Harness 后重新调用，不强制结束当前进程。只有 ZIP 时工程数为 0 属正常情况。原生 Harness 从启动配置发现 MCP，单独复制 ZIP 不会注册工具。
4. MCP 工具只返回只读事实和提示。用户明确要求工程改动时，Agent 自己直接调用 CLI，并遵循 [M8 CLI 流程](tools/M8-CLI直接操作流程.md)，在隔离副本里工作、逐批回读并执行原生复验。MCP 不写工程或代 Agent 运行 CLI。板语本身不调用在线模型，Harness 使用工具结果时遵循其模型设置。

## 更换工程目录、检查和移除

- 可以把完整工程文件夹放到工作目录下，保留 `.eprj3` 主文件及其所有配套目录。也可以在安装命令末尾加 `--workspace "工程所在的上级目录"` 并重跑，路径必须存在。已有工作区不会随 Harness 聊天目录自动切换。
- 用 `--check` 替换 `--install` 即可检查注册与 stdio，不写配置。重复安装相同版本和路径不会重复追加配置。
- 用 `--remove` 替换 `--install` 仅移除本包管理的注册段，保留安装文件、备份和工程。若配置已由外部编辑，请先核实，避免整份覆盖或随意删除。
- 运行时入口为 `src/banyu/stdio.py`。依赖见 `requirements-dsh.txt`。12 个 MCP 工具全部标记只读，另有开始工作与 CLI 操作流程和硬件审查三个提示词。不含用户工程、模型密钥、嘉立创程序或 Python 安装包。

### 开发版只读范围

banyu_pcb_context 的 copperLayers 列出已启用的顶层、底层及 SIGNAL 内层。独立 PAD 目前仅接收无网络、同心且孔径等于外径的圆形非金属化孔。excludedPanelCount 标出只计入指纹、未分析的 epan2 文件数。ruleSelectors 仅展示生效日志中保留的选择器，不能由此认定全部规则优先级。savedEvidence.freshness 保持 unknown。只读支持不放宽编辑或修复检查。

## M10 只读审查契约

调用 banyu_open_project 失败会解除原绑定。工程改变后须重新绑定。banyu_pcb_context(include_review=true) 的 reviewFacts 按全板网络名排序，用 offset 和 limit 独立分页，不跟随对象过滤。长度只累计分层直线，宽度单位 mil。每网仅返回前 16 个焊盘 ID。网络归属不能证明导通。savedFillFlags 仅统计保存记录的填充标志，不能据此计算孤岛数。savedEvidence.freshness 始终为 unknown。检查结果只适用于绑定指纹和相应时间。

identity 描述保存文档，未连接的项目 UUID 和 CLI 版本留空。netClasses 记录 NET.netType 原文。kind=constraint 读取信号层 CONSTRAINT 区域，ruleSelectors 保留选择器及顺序。默认、分层、网络类和区域冲突须以原生配置回读及目标对象 DRC 为准。只读解析对不支持的几何会拒绝绑定。独立孔、内层及约束区域不会放开编辑限制。

通过 MCP 提示 banyu_hardware_review 获取审查流程。此包供开发复验，未通过独立留出评测。实际 CLI 操作仅在获授权的独立副本由 Agent 执行。

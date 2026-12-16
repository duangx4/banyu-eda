# A05 项目规则建议

2026-12-16。双路指示板原版和改版均通过嘉立创 EDA 的 ERC 和严格 DRC。给定「AUX 至少 0.45 mm」这一项目条件后，原版有 4 段线不满足，改版全部满足。板语同时保留两项结论，并在本地报告中列出相关线段的层号、起点、终点和线宽。

## 在本机复验

先运行[三案复跑](case-replay.md)。以下命令在仓库根目录执行。`$py` 用复跑时的解释器，`$index` 选择该轮脚本打印的完整索引路径。

```powershell
$index = Get-Item -LiteralPath (Read-Host '输入本轮 index.json 路径')
$cases = Get-Content -LiteralPath $index.FullName -Raw -Encoding utf8 | ConvertFrom-Json
if (-not $cases.passed -or $cases.current -ne 'complete') { throw '该轮复跑未通过' }
$runs = $index.Directory.Parent.FullName
$py = './native-replay/cases-env/Scripts/python.exe'
$profile = 'cases/boardkit/indicator-rules.toml'
foreach ($version in 'original','modified') {
    $run = Join-Path $runs $cases.cases.AUX.$version
    & $py -I -B -X utf8 experiments/omp-base/banyu.py kit --run $run --rule-profile $profile
    Write-Output "$version exit=$LASTEXITCODE"
}
```

原板预期 `exit=1`，应看到 4 段不足和待确认的 AUX 加宽建议。改版预期 `exit=0`。只看退出码无法区分项目冲突和输入错误，还需核对本次打印的 `kit-report-*/report.json`。如果新运行未生成有效报告，不能引用历史结果。该命令不会打开编辑器或调用模型。

## 判定范围

输入为已复验的完整 BoardKit 归档目录和本机 TOML。先由 `checked_run` 复核原生文件、重开结果、网络、BOM 和制造摘要。报告的 `ruleAdvice` 记录工程、配置和归档的摘要。每次运行的 `approved` 与 `applied` 都为 `false`。

| 层次 | 依据 | 输出与范围 |
| --- | --- | --- |
| `schematic` | 已核对的设计输入、LED 参数、供电关系和已声明的引脚范围 | 按 [analyze](../../../tools/boardkit/design.py) 复算标称电流、余量、功率和稳压级损耗。未声明的引脚不计入电压检查 |
| `native` | 原生 PCB 的规则模板名称与 `reopened/reopen.json` | 复核 ERC、严格 DRC 及 8 个检查组。该结果只描述重开时使用的规则 |
| `project` | [规则文件](../../../cases/boardkit/indicator-rules.toml)、原生走线与过孔、已验证的丝印及阻焊开窗数据 | 各项记录适用对象、方向、目标和实际值，单位 mm。线宽冲突可给出 `suggestedChanges` 供预览 |

`board` 必须与设计名相符，`source` 写明条件来源。数值必须为有限正数。下列各项可按工况选填。示例制造条件为构造输入，实际下单需按所选工艺重新核对。

| 字段 | 核对方式 |
| --- | --- |
| `minWidthMm` | 按网络设置最小线宽。与 `fabrication.minTrackMm` 同时存在时取较大值。逐段读取顶底层原生直线，坐标从板框左上角起算，向右、向下为正 |
| `maxLengthMm` | 按网络累计直线段长度，包含分支，按原生读回网格保留 4 位小数。未计入过孔和铜皮，也未提取端到端路径 |
| `fabrication.minTrackMm` | 适用于所有读回的顶底层走线，含未单列的网络 |
| `fabrication.minDrillMm`、`minAnnularRingMm` | 仅检查过孔。孔环名义宽度为外径减孔径后除以 2，未计钻孔偏移 |
| `fabrication.minSilkToMaskMm` | 顶层丝印至顶层阻焊开窗的最小净距，来自该次 Gerber 复验 |

`met` 只表示列出的适用项目条件已满足。`conflict` 表示至少一项冲突。缺失目标网络走线等证据时该项为 `unknown`，无过孔时孔径及孔环为 `notApplicable`。若无冲突但有未知项，或所有项都不适用，结果为 `review`。`conflict` 和 `review` 均返回 1。错工程、错网、未知字段和混用建板选项会停止。

线宽建议取项目下限、同网已有最大宽度和已声明设计宽度中的最大值。只有在本机路由器支持的 0.15 至 2 mm 内才列出候选。模型选择 `rules` 时仍只收到原生检查计数。规则报告不写入编辑器设置，线宽建议须另行预览、确认并在工程副本验证。实际载流能力仍需铜厚、叠层、负载、回流、压降和温升条件。

## 实测对照

沿用嘉立创 EDA 专业版 `4.1.128.eafc08c8` 的重开归档，Python 3.12.7。各板均读回 `JLCPCB Capability(Two Layers Board)` 模板，ERC 与 8 组严格 DRC 零错误。

| 工况 | 项目条件 | 核对结果 |
| --- | --- | --- |
| 指示板原版 | AUX 最小线宽 0.45 mm | 4 段均为 0.30 mm。仅建议更改 AUX，与 [widen.toml](../../../cases/boardkit/widen.toml) 一致 |
| 指示板改版 | 同上 | 4 段均为 0.45 mm，其他 10 段及 4 孔不变。无新增变更建议 |
| 终端主控板 | V12 全网长度不超过首版值 | 15.2642 mm 增至 65.8673 mm，增加 50.6031 mm |
| JSON 委托主控板 | 同上 | 15.2642 mm 增至 70.6957 mm，增加 55.4315 mm |

指示板 AUX 与 LOGIC 标称负载分别为 3 和 1.3 mA，距两路各 20 mA 的题设上限还有 17 和 18.7 mA。读回过孔孔径 0.30 mm、名义环宽 0.15 mm、顶层丝印到开窗净距 0.07249 mm。分别满足合成工况的 0.25、0.12 和 0.05 mm 下限。0.45 mm 来自本次变更要求，无载流量推算。

主控板用[两份左侧首版](terminal-pilot.md#电源入口换边)的实测线长作为[额外对照条件](../../../cases/boardkit/inlet-rules.toml)。这项条件可揭示换边代价，不改变原试题对位置、线束与针序的验收结论。建议对照实际电源路径检查回流、压降和抗干扰能力。

## 复跑记录

2026-12-16，将本次程序从 Git 索引导出至空目录，使用[三案独立环境](case-replay.md#公开源码复验)。R4 用时 47.91 秒，J2 用时 67.89 秒，含规则复核的双路指示板用时 219.77 秒，合计 335.57 秒。加宽前后分别检出 1 和 0 项项目规则冲突，每份报告有 8 项项目检查，原生严格 DRC 另计。两版各 12 份归一化制造文件与 `b16542d` 下载版相应工程一致。改版归档 SHA-256 为 `a399ebc14cc692344f8359636832b303ad6ba9900d7357451761b8b0c573e6f9`。

[7 项规则测试](../../../experiments/omp-base/test_rule_advice.py)在本机和独立环境均通过。完整环境 OMP Python 164 项、Bun 48 项、B05 Python 82 项通过。独立环境的 OMP Python 154 项通过，依赖本机归档或可选组件的 10 项跳过。Bun 单独执行测试时，若 `python` 不在 PATH，需按[本机运行说明](../../../experiments/omp-base/README.md)设置 `BANYU_PYTHON`。首次缺少该设置，9 项无法启动解释器，指定 Python 3.12.7 后全部通过。

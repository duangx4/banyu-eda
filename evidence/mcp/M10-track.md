# 同样是 DRC 0，改版能通过原来的线宽要求吗？

2026-12-26 · Windows x64，Python 3.12，嘉立创专业版 lceda-pro 4.1.128.eafc08c8。[下载离线报告](M10-track.html)后用浏览器打开，默认显示混合改版。[工作单](../../tools/M10-清零原因复验工作单.md) · [MCP 调用](../../MCP接口说明.md) · [原生复验](../../experiments/omp-base/check_m10_drc.py)

## 两段违规怎样变成零

在公开 [555 Breathe v1](../../practice/555-breathing/native-checked/v1/Breathe) 的新副本中，将 VLED 顶层 ie273 和底层 ie286 各改为 4 mil，默认最小线宽设为 5 mil。保存后冻结为原版，另建五个改版。表中线宽按顶层、底层排列，单位均为 mil。最后四列是原生违规段数。

| 改版 | 改后线宽 | 新下限 | 原线原限 | 原线新限 | 改后原限 | 改后新限 |
|---|---|---:|---:|---:|---:|---:|
| 两段加宽 | 8、8 | 5 | 2 | 2 | **0** | 0 |
| 仅放宽下限 | 4、4 | 3 | 2 | 0 | **2** | 0 |
| 加宽一段并放宽下限 | 8、4 | 3 | 2 | 0 | **1** | 0 |
| 只加宽一段 | 8、4 | 5 | 2 | 2 | 1 | 1 |
| 仅新增未选用的 3 mil 规则 | 4、4 | 5 | 2 | 2 | 2 | 2 |

混合改版中，顶层 ie273 已达到原要求。底层 ie286 仍为 4 mil，只有按新下限才合格。评审者可以要求改宽底层，或核对是否已批准采用 3 mil 下限。即便已获批准，该段依赖规则变化的事实仍然成立。

**反例**。另用 [RailCheck 开发实验](M10-rail.md)已有的原版和成功加宽副本执行双工程比较。14 条直线中 3 条加宽，前后下限都是 5 mil，四组检查全为 0，返回 `no_initial_violation`。该板曾用于开发，不能计为独立留出。

## 复验依据

1. [原生脚本](../../experiments/omp-base/m10_tracks.js)由官方 CLI 在隔离副本中执行。核对 PCB 身份，保存后关闭，再从新副本重开。每次先查自身配置，再只替换默认 TRACK 最小线宽。即使没有显式保存，关闭时也可能持久化配置，所以每次测量使用一次性副本，并核对输入文件指纹。未写全局模板。
2. [只读比较器](../../tools/boardkit/m10_tracks.py)核对同板身份、直线集合、网络、层、端点、锁和宽度，逐段计算四种组合。555 每格核对 134 条直线。注入故障的两段首次原生保存时端点取四位小数，固定原版后版本间要求端点一致。边界值等于下限时计为合格。
3. 核对原生返回的默认规则、每网 TRACK 选择和实际线段。保存版 stroMin 按 mil 解释，CLI 规则表值用 mm，本版原生错误参数中的宽度乘 10 得 mil。把严格 DRC 错误树中的 ID、层、规则、上下限和实测宽度与详细检查的对象及保存版逐项比对。八个分组都须存在，失败检查项为零。Physical Error 中一个 Track 类别可包含两段错误，按叶节点计数。
4. 相同的原版与下限复用测量。每轮演示有 6 次写副本、7 次重开复验，共 13 个已关闭会话。两轮完整演示均得到表中集合。另用双工程入口分别复现混合改版和 RailCheck，每次关闭两个会话。旧记录套到相同场景的另一轮工程也会因指纹变化而被拒绝。

## 同模型对照

OpenCode Go DeepSeek V4.1 Flash，温度 0，关闭思考，每题独立单次请求，上限 2200 输出 token。五个场景加一题假定已批准放宽，六道题相互关联。基础组给出原线宽、改后线宽、层、两套下限、闲置规则、审批状态和末次 DRC。脚本用真实 MCP stdio 获取复验结果，再将额外证据投影为数字与 A、B 代号。每题交替两组请求顺序。工程内容、原始 ID、日志和答案留在本机。

| 轮次与输入 | 完全正确 | 漏列 | 多列 | 总用时 / 秒 | 总 token |
|---|---:|---:|---:|---:|---:|
| 第一轮基础 | 3/6 | 0 | 4 | 8.923 | 1522 |
| 加四组违规列表 | 2/6 | 2 | 5 | 9.454 | 1866 |
| 第二轮基础 | 1/6 | 2 | 6 | 9.110 | 1522 |
| 仅追加改后两组违规列表 | 4/6 | 0 | 2 | 7.593 | 1684 |

正确要求四个代号集合及处置判断全部匹配。漏列和多列按每个集合中的代号累计，24 次回复均可判分。用时为请求耗时合计，不含原生复验与 MCP 预处理。第二轮为看过首轮结果后追加的诊断。基础组也有波动，样本小且复用同一块板，无法确认稳定增益。测试只涉及证据的展示方式，未测模型主动选择工具或用户实际审查效率。

## 从仓库根目录复现

使用 Windows Python 3.12，安装 [MCP 依赖](../../tools/boardkit/requirements-mcp.txt)。原生运行要求上述版本的 lceda-pro 在 PATH 中，保留断言。运行前确认已获授权在本机副本上操作。原始演示工程由仓库提供，运行无需模型。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -B -X utf8 -m unittest tools.boardkit.test_m10_tracks experiments.omp-base.test_m10_drc
& $py -B -X utf8 experiments/omp-base/check_m10_drc.py --demo
```

取本次命令输出的 index.html 所在目录作为下文的 $demo，用本次真实目录名替换示例中的运行目录。保留这个目录中的所有副本和记录。

```powershell
$demo = "native-replay/m10/运行目录"
& $py -B -X utf8 experiments/omp-base/check_m10_drc.py --audit $demo
& $py -B -X utf8 experiments/omp-base/check_m10_drc.py --compare "$demo/before/Breathe" "$demo/mixed/Breathe"
& $py -B -X utf8 tools/mcp-dsh/build.py
& $py -B -X utf8 experiments/omp-base/check_m10_stdio.py $demo --zip native-replay/Banyu-MCP-M10-DSH-candidate.zip
```

双工程模式可换成两份可信、独立、完整的工程目录。输出到新的运行目录。离线复核双工程结果时用 `--audit 比较运行目录 --inputs 原目录 改后目录`。将生成的 candidate.track-cross.json 放入两份工程的共同工作区，绑定改后工程，按接口说明指定相对路径。对同一次演示可直接用 mixed.track-cross.json。MCP 服务不会启动 CLI。源码驱动脚本与演示工程不随 ZIP 分发。

模型实验见 [check_m10_review.py](../../experiments/omp-base/check_m10_review.py)。在已配置且获授权使用对应模型的环境，用演示目录加 `--online` 运行第一种输入，追加 `--focused` 运行第二种输入。会发出计费请求。已有本机记录用演示目录加 `--audit 对照运行目录` 离线复核。原始请求和响应不随仓库分发。

## 适用边界

仅验证双层板、单一默认 TRACK 最小线宽和稳定直线对象。原下限作为比较基准，其审批状态需另核。遇到网络类、区域、分层覆盖、端点或对象集合变化、其他 DRC 错误、检查缺项或版本不符，停止原生归因。保存版推算无法替代原生检查。可信本机记录的一致性核对无法鉴别刻意伪造的完整记录。未覆盖所有规则、整板变更、载流能力、制造与实物验收。未在用户 Harness 中安装或验证整套操作。

候选包 `Banyu-MCP-M10-DSH-candidate.zip` 含 66 个文件，保留 12 个只读工具和三个提示词。SHA-256 为 `2eabed9034f4f655e24dd3f3449d1c59680ca82ab33d0d593318ecf76a5cbde3`。

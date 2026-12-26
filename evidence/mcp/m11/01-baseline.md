# M11.1 迁移基线与工作单

2026-12-26，Windows x64，Python 3.12.7。基线为 `feature/mcp-m10@d4b21df`。开发分支为 `feature/mcp-m11`，独立工作树。完整状态、分支和远端清单、运行日志及重建包留在本机 `native-replay/m11/20261226T082217Z-baseline/`。本轮没有打开用户工程或安装客户端。

## 迁移依据

- [能力台账](01-migration.csv)和[依赖核查](01-dependencies.md)记录生产者、调用方、测试、来源和回退点。只读入口按 M10 契约迁移。主树仍保留单独的会话与设计开发，待验证能力继续隔离。
- [SDK 契约](../../../tests/contracts/m10/README.md)固定 12 个只读工具、3 个提示词、25 项行为。先回放源码与解包版本，后续仅接受有记录的差异。
- [双路指示板](../../../tests/fixtures/indicators/README.md)的输入、逐脚答案和错支路反例均为本项目自制。5 V 和 3.3 V 各只准改指定直线，从 6 mil 到 10 mil。对照任务逐项检查，错向候选必须拒绝。该合成用例只验证读取与变化范围。原生可编辑性和实际改版另验。
- 按[赛事规则](../../../rules/赛事规则.md)和[目标表](../../../立项文案与目标验收表.md)保留开发记录。原始工程、日志、第三方来源待核实的资料不随台账发布。

## 快照时的工作树

用 `git worktree list --porcelain`、逐树 `git status --short --branch -uall`、`git branch -vv` 及 `git ls-remote --heads origin` 核对。表中修改含已跟踪文件的增删，未跟踪按文件计数，忽略项除外。

|分支或状态|提交|远端情况|修改|未跟踪|
|---|---|---|---:|---:|
|main|d3f5f42|领先 1，远端 a6d258c|49|351|
|feature/mcp-release-2026-12-23|ba64fe6|落后 6，远端 93f2040|7|4|
|分离的 HEAD|d3f5f42|无跟踪|13|30|
|feature/mcp-m7|f3c2e5f|一致|2|1|
|feature/mcp-m8|f3c2e5f|无同名远端|16|11|
|feature/mcp-m9|3569ca9|一致|0|0|
|feature/mcp-m10|d4b21df|一致|0|0|
|feature/mcp-m11|d4b21df|新建时无同名远端|0|0|
|feature/handoff-guard|f089e5e|一致|0|0|

`main...d4b21df` 左右独有提交数 1 和 23。仅在 M11 树迁移，无覆盖或清理。M10 用 `tools/mcp-dsh/build.py --output <新文件>` 重建共 66 个文件，SHA-256 与既有包相同，为 `2eabed9034f4f655e24dd3f3449d1c59680ca82ab33d0d593318ecf76a5cbde3`。

## 回归记录

在 d4b21df 根目录用 `python -B -X utf8` 运行。各组覆盖有交集，不能相加为独立用例数。

|范围|入口|实测|
|---|---|---|
|聚焦|unittest 的 tools.boardkit.test_m8_extract、test_m8_query、test_m9_evidence、test_m9_paths、test_m10_tracks 和 experiments.omp-base.test_m10_drc|62 通过|
|BoardKit|tools/boardkit/test_*.py 按 tools.boardkit 模块名运行|60 通过。首次直接 discover 丢失相对导入上下文，6 个模块未加载，原日志已留存|
|安装器|unittest tools/mcp-dsh/test_configure.py|6 通过，临时配置|
|OMP|unittest discover -s experiments/omp-base -v|239 项中 232 通过、7 跳过。缺传感器和 TI 手册各 1、换边工程 1、X1 归档 3、C.3 归档 1|
|B05|unittest discover -s practice/B05 和 experiments/banyu-bench/B05 分开运行|82 与 8 通过|
|SDK|[M9 命令](../M9.md)中的 check_mcp_workspace、check_mcp_stdio 两种入口、check_m92_stdio|4 组均通过|
|M10 历史 SDK|[历史回放](../M10-track.md)，045137Z 演示及既有 ZIP|过期、匹配、篡改、放宽和重绑通过，未重跑 EDA|

[双会话新回归](../../../tests/workspace/check_stdio.py)在旧版复现两处不足。仅原理图变化后，查线仍返回 available，无参查报告返回 unavailable。M11 要求两者均返回 stale，重绑前不得沿用旧版本。此修正独立于原 25 项契约。

## 后续验收顺序

1. M11.2 抽取工程读取、身份、版本和绑定，脱离 OMP 与练习目录验证。M11.3 再迁移几何、路径、资料、线宽和报告分析，保留未知状态。
2. M11.4 保留无参兼容，增加普通副本与原版比较，覆盖漏改、越界、规则变化、文件未覆盖及身份冲突。最小包在干净目录实跑。
3. M11.5 只由获授权 Agent 直接操作官方 CLI，在副本执行双向任务并独立重开，逐脚和 BOM 对照，两轮 ERC、严格 DRC 八组完整。MCP 始终只读。
4. M11.6–8 再验单包安装升级移除、公开文档与案例、真实客户端新建和改版。人工作业、模型自主、原生与实物分别记账。当前不作完整试用或制造批准。

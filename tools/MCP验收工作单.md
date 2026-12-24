# 板语 MCP 验收工作单

## 交付物

- `tools/boardkit/mcp_stdio.py` 与分层 MCP 实现，提供本机 stdio 工程发现、只读分析、局部副本修复和复验工具。
- `experiments/omp-base/mcp_service.py` 是独立启动入口，不依赖 OMP GUI 或命令分派。
- `tools/boardkit/requirements-mcp.txt` 锁定官方 MCP Python SDK 版本。
- [MCP接口说明](../MCP接口说明.md) 记录启动方式、参数契约、状态解释和能力边界。
- [MCP项目进度](../MCP项目进度.md) 记录当前完成项、遗留项和验证归属。
- `experiments/omp-base/test_mcp.py`、`check_mcp_stdio.py`、`check_mcp_board.py`、`check_mcp_flash.py` 作为单元、协议、原生 EDA 和模型回归入口。
- `evidence/mcp/` 保存阶段记录、固定合成题结果、模型调用轨迹和哈希。

## 验收工况与标准

| 工况 | 判定标准 | 证据位置 |
|---|---|---|
| 首次接入工作区 | 未明确目标时提供问题和选项，明确目标后跳过菜单。目录变动后同会话重扫，发现阶段不写入 | [M6.1工作区与意图](../evidence/mcp/M6.1工作区与意图.md) |
| 工作区工程发现和绑定 | 只访问启动时指定目录，越界目标拒绝，查询可返回当前指纹 | [M1工程发现](../evidence/mcp/M1工程发现.md)、SDK 回归 |
| 旧报告读取 | 违规样例有具体对象与坐标，缺少指纹为 `unverified`，工程变化为 `stale` | [MCP接口说明](../MCP接口说明.md)、报告夹具单测 |
| 参数和写入保护 | 非法任务、网络、层、坐标及数量拒绝，源输入文件 SHA-256 不变 | `test_mcp.py`、`check_mcp_stdio.py` |
| 合成板局部修复 | 只更改指定网络，原生保存重开后两轮 ERC 和严格 DRC 为零，BOM/逐脚网表一致 | [M3原生复验闭环](../evidence/mcp/M3原生复验闭环.md) |
| LLM 工具使用 | 模型先读事实，首次非法参数被拒后自行修订，再要求独立复验且结论一致 | [M5DeepSeekFlash联测](../evidence/mcp/M5DeepSeekFlash联测.md) |
| 遗留失败负例 | 失败返回真实阶段、报告和副本，不把部分改善当作整板通过 | [公开练习板闭环](../evidence/mcp/M3原生复验闭环.md)；原始 GND 工程仍失败，本机另有一个范围受限的通过候选，其详细资料不公开 |

## 复跑命令

在赛项目录、Python 3.12 和嘉立创 EDA/CLI 可用的机器上运行。

```powershell
$py = "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe"
& $py -I -B -X utf8 experiments/omp-base/test_mcp.py
& $py -I -B -X utf8 experiments/omp-base/check_mcp_workspace.py
& $py -I -B -X utf8 experiments/omp-base/check_mcp_stdio.py --workspace practice/555-breathing/native-checked/v1/Breathe
& $py -I -B -X utf8 experiments/omp-base/check_mcp_board.py
```

DeepSeek 合成题会调用现有 OpenCode Go 凭据，可能产生账户用量。仅在用户已授权的账户和模型范围内运行。

```powershell
& $py -I -B -X utf8 experiments/omp-base/check_mcp_flash.py --retry-test
```

## 当前结果

M6 新增 4 个工具，已通过空目录建板和指定历史工程副本复验。`banyu_verify_board()` 无参改为预览。详见 [M6 软件交付](../evidence/mcp/M6工作区交付.md)。以下为先前基线。

截至 2026-12-24，MCP 单测 18 项通过。GitHub 提交 `ba64fe6` 的全新检出中，stdio SDK 单工程/固定工作区、公开练习板隔离修复、保存重开和 BOM/网表复验通过。DeepSeek Flash 合成题的在线记录见 M5。本机原始 GND 工程仍失败；另一个隔离候选及独立复验副本通过，但候选还调整了既有非目标网络。该私有候选不属于公开练习板验收。

本工作单不要求 OMP 集成、用户工程修改、实物打样或制造批准。它们属于后续独立验收范围。下一阶段按 [MCP 用户工程首轮接入工作单](MCP用户工程验收工作单.md) 执行。
